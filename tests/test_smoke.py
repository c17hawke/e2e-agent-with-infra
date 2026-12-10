"""Offline tests: fake models / retrievers, no network, no database, no .env needed."""

from __future__ import annotations

from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
    GenericFakeChatModel,
)
from langchain_core.messages import AIMessage

from e2e_agent.agents.orchestrator import build_orchestrator
from e2e_agent.agents.rag_agent import NOT_FOUND_ANSWER, build_rag_graph
from e2e_agent.ingest import load_chunks


class FakeRetriever:
    def __init__(self, docs: list[Document]):
        self.docs = docs
        self.queries: list[str] = []

    def invoke(self, input: str, **kwargs):
        self.queries.append(input)
        return self.docs


class ToolCallingFake(FakeMessagesListChatModel):
    """Fake chat model that accepts bind_tools (needed by create_agent)."""

    def bind_tools(self, tools, **kwargs):
        return self


def test_corpus_chunks_have_sources():
    chunks = load_chunks()
    assert len(chunks) >= 5
    assert all(c.metadata["source"].endswith(".md") for c in chunks)


def test_rag_graph_answers_with_sources():
    docs = [
        Document("Employees get 24 days PTO.", metadata={"source": "hr_policies.md"}),
        Document("Scout S2 flies 38 minutes.", metadata={"source": "product_specs.md"}),
    ]
    # rewrite -> grade(doc1) -> grade(doc2) -> generate
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage("nimbus pto days"),
            AIMessage("yes"),
            AIMessage("no"),
            AIMessage("24 days [hr_policies.md]"),
        ]
    )
    retriever = FakeRetriever(docs)
    result = build_rag_graph(model=model, retriever=retriever).invoke(
        {"question": "How much PTO do I get?"}
    )
    assert retriever.queries == ["nimbus pto days"]
    assert result["sources"] == ["hr_policies.md"]
    assert "24 days" in result["answer"]


def test_rag_graph_not_found_when_nothing_relevant():
    model = GenericFakeChatModel(messages=iter([AIMessage("query"), AIMessage("no")]))
    retriever = FakeRetriever([Document("irrelevant", metadata={"source": "faq.md"})])
    result = build_rag_graph(model=model, retriever=retriever).invoke({"question": "Weather?"})
    assert result["answer"] == NOT_FOUND_ANSWER
    assert result["sources"] == []


def test_orchestrator_routes_to_knowledge_base():
    rag_model = FakeMessagesListChatModel(
        responses=[AIMessage("q"), AIMessage("yes"), AIMessage("CEO is Asha Verma")]
    )
    rag = build_rag_graph(
        model=rag_model,
        retriever=FakeRetriever(
            [Document("CEO Asha Verma", metadata={"source": "company_overview.md"})]
        ),
    )
    orchestrator_model = ToolCallingFake(
        responses=[
            AIMessage(
                "",
                tool_calls=[
                    {"name": "ask_knowledge_base", "args": {"question": "Who is CEO?"}, "id": "c1"}
                ],
            ),
            AIMessage("The CEO is Asha Verma."),
        ]
    )
    # The web agent is never called in this scenario; any compiled graph works as a stand-in.
    web_agent = build_rag_graph(model=rag_model, retriever=FakeRetriever([]))
    agent = build_orchestrator(
        model=orchestrator_model, rag_graph=rag, web_agent=web_agent, checkpointer=True
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Who is the CEO of Nimbus?"}]},
        config={"configurable": {"thread_id": "t1"}},
    )
    tool_msgs = [m for m in result["messages"] if m.type == "tool"]
    assert tool_msgs and tool_msgs[0].name == "ask_knowledge_base"
    assert "company_overview.md" in tool_msgs[0].content
    assert result["messages"][-1].content == "The CEO is Asha Verma."
