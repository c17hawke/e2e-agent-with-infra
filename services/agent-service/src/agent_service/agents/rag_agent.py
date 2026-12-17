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
from agent_service.prompts import (
    RAG_ANSWER,
    RAG_GRADE_DOCUMENT,
    RAG_REWRITE_QUERY,
    PromptProvider,
    get_prompt_provider,
    system_prompt_text,
    with_prompt,
)

NOT_FOUND_ANSWER = "I could not find information about this in the Nimbus Robotics knowledge base."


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
    prompts: PromptProvider | None = None,
    canary: str | None = None,
) -> CompiledStateGraph:
    """Compile the RAG graph (use ``ainvoke``). ``model``/``retriever``/``prompts`` can be injected.

    Prompts are fetched on each run, so Langfuse prompt edits apply without a restart.
    ``canary`` overrides ``PROMPT_CANARY`` for the system prompts (``""`` = none).
    """
    if model is None:
        model = get_chat_model("worker")
    if prompts is None:
        prompts = get_prompt_provider()
    if retriever is None:
        from agent_service.config import get_settings
        from agent_service.mcp_tools import McpRetriever

        settings = get_settings()
        retriever = McpRetriever(settings.knowledge_mcp_url, k=k, headers=settings.mcp_headers)

    def rewrite_query(state: RAGState) -> RAGState:
        prompt = prompts.get(RAG_REWRITE_QUERY)
        msg = with_prompt(model, prompt).invoke(
            [SystemMessage(system_prompt_text(prompt, canary)), HumanMessage(state["question"])]
        )
        return {"search_query": message_text(msg) or state["question"]}

    async def retrieve(state: RAGState) -> RAGState:
        query = state.get("search_query") or state["question"]
        return {"documents": await retriever.ainvoke(query)}

    def grade_documents(state: RAGState) -> RAGState:
        docs = state.get("documents", [])
        if not docs:
            return {"documents": []}
        prompt = prompts.get(RAG_GRADE_DOCUMENT)
        inputs = [
            [
                SystemMessage(system_prompt_text(prompt, canary)),
                HumanMessage(f"Question: {state['question']}\n\nDocument:\n{d.page_content}"),
            ]
            for d in docs
        ]
        verdicts = with_prompt(model, prompt).batch(inputs)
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
        prompt = prompts.get(RAG_ANSWER)
        msg = with_prompt(model, prompt).invoke(
            [
                SystemMessage(system_prompt_text(prompt, canary, context=context)),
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
