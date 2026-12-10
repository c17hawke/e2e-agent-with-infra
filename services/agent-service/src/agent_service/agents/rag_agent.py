"""RAG agent: an explicit LangGraph StateGraph over the knowledge base (via knowledge-mcp).

START -> rewrite_query -> retrieve -> grade_documents -+-> generate  -> END
                                                       +-> not_found -> END
"""

from __future__ import annotations

from typing import Any, Protocol, TypedDict

from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent_service.llm import get_chat_model, message_text

NOT_FOUND_ANSWER = "I could not find information about this in the Nimbus Robotics knowledge base."

REWRITE_PROMPT = (
    "Rewrite the user's question into a concise search query for a semantic vector search over "
    "internal company documents (HR policies, product specs, engineering handbook, FAQ). "
    "Return only the query text."
)

GRADE_PROMPT = (
    "You judge whether a document chunk is relevant to a question. "
    "Answer with exactly one word: yes or no."
)

ANSWER_PROMPT = (
    "You are the Nimbus Robotics knowledge-base assistant. Answer the question using ONLY the "
    "context below. If the context is insufficient, say so. Be concise and cite sources inline "
    "like [hr_policies.md].\n\nContext:\n{context}"
)


class Retriever(Protocol):
    async def ainvoke(self, input: str, **kwargs: Any) -> list[Document]: ...


class RAGState(TypedDict, total=False):
    question: str
    search_query: str
    documents: list[Document]
    answer: str
    sources: list[str]


def build_rag_graph(
    model: BaseChatModel | None = None,
    retriever: Retriever | None = None,
    k: int = 4,
) -> CompiledStateGraph:
    """Compile the RAG graph (use ``ainvoke``). ``model``/``retriever`` can be injected."""
    if model is None:
        model = get_chat_model("worker")
    if retriever is None:
        from agent_service.config import get_settings
        from agent_service.mcp_tools import McpRetriever

        retriever = McpRetriever(get_settings().knowledge_mcp_url, k=k)

    def rewrite_query(state: RAGState) -> RAGState:
        msg = model.invoke([SystemMessage(REWRITE_PROMPT), HumanMessage(state["question"])])
        return {"search_query": message_text(msg) or state["question"]}

    async def retrieve(state: RAGState) -> RAGState:
        query = state.get("search_query") or state["question"]
        return {"documents": await retriever.ainvoke(query)}

    def grade_documents(state: RAGState) -> RAGState:
        docs = state.get("documents", [])
        if not docs:
            return {"documents": []}
        prompts = [
            [
                SystemMessage(GRADE_PROMPT),
                HumanMessage(f"Question: {state['question']}\n\nDocument:\n{d.page_content}"),
            ]
            for d in docs
        ]
        verdicts = model.batch(prompts)
        relevant = [
            d
            for d, v in zip(docs, verdicts, strict=True)
            if message_text(v).lower().startswith("yes")
        ]
        return {"documents": relevant}

    def route_after_grading(state: RAGState) -> str:
        return "generate" if state.get("documents") else "not_found"

    def generate(state: RAGState) -> RAGState:
        docs = state["documents"]
        context = "\n\n---\n\n".join(
            f"[{d.metadata.get('source', 'unknown')}]\n{d.page_content}" for d in docs
        )
        msg = model.invoke(
            [
                SystemMessage(ANSWER_PROMPT.format(context=context)),
                HumanMessage(state["question"]),
            ]
        )
        sources = sorted({d.metadata.get("source", "unknown") for d in docs})
        return {"answer": message_text(msg), "sources": sources}

    def not_found(state: RAGState) -> RAGState:
        return {"answer": NOT_FOUND_ANSWER, "sources": []}

    builder = StateGraph(RAGState)
    builder.add_node("rewrite_query", rewrite_query)
    builder.add_node("retrieve", retrieve)
    builder.add_node("grade_documents", grade_documents)
    builder.add_node("generate", generate)
    builder.add_node("not_found", not_found)

    builder.add_edge(START, "rewrite_query")
    builder.add_edge("rewrite_query", "retrieve")
    builder.add_edge("retrieve", "grade_documents")
    builder.add_conditional_edges("grade_documents", route_after_grading, ["generate", "not_found"])
    builder.add_edge("generate", END)
    builder.add_edge("not_found", END)
    return builder.compile(name="rag_agent")
