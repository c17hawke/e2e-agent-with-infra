"""Orchestrator agent: routes questions to the RAG agent and/or the web agent.

Uses the "sub-agents as tools" pattern: each sub-agent is a compiled LangGraph graph wrapped
in a tool that the orchestrator (`create_agent`) can call.
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from e2e_agent.agents.rag_agent import build_rag_graph
from e2e_agent.agents.web_agent import build_web_agent
from e2e_agent.llm import get_chat_model, message_text

ORCHESTRATOR_SYSTEM_PROMPT = """You are the orchestrator of a small team of agents.

Tools:
- ask_knowledge_base: internal knowledge about the company Nimbus Robotics (company facts, \
leadership, products & pricing, HR policies, engineering handbook, internal FAQ).
- search_web: current or public information from the internet (news, releases, other \
companies, general knowledge that may have changed).

Rules:
1. Questions about Nimbus Robotics -> ask_knowledge_base.
2. Questions about the outside world or anything time-sensitive -> search_web.
3. If a question needs both (e.g. comparing Nimbus with a public competitor), call both.
4. Answer small talk directly without tools.
5. Never invent facts; base your final answer on tool results and keep their citations."""


def build_orchestrator(
    model: BaseChatModel | None = None,
    rag_graph: CompiledStateGraph | None = None,
    web_agent: CompiledStateGraph | None = None,
    checkpointer: BaseCheckpointSaver | None | bool = True,
) -> CompiledStateGraph:
    """Compile the orchestrator.

    ``checkpointer=True`` (default) attaches an in-memory checkpointer for multi-turn chat;
    pass ``None`` when a platform (e.g. ``langgraph dev``) provides persistence.
    """
    if model is None:
        model = get_chat_model("orchestrator")
    if rag_graph is None:
        rag_graph = build_rag_graph()
    if web_agent is None:
        web_agent = build_web_agent()

    @tool
    def ask_knowledge_base(question: str) -> str:
        """Answer a question from the internal Nimbus Robotics knowledge base (pgvector RAG).

        Args:
            question: A complete, self-contained question about Nimbus Robotics.
        """
        result = rag_graph.invoke({"question": question})
        sources = ", ".join(result.get("sources", [])) or "none"
        return f"{result['answer']}\n\n(Knowledge-base sources: {sources})"

    @tool
    def search_web(query: str) -> str:
        """Search the public web for current information and return a sourced answer.

        Args:
            query: A complete, self-contained research question.
        """
        result = web_agent.invoke({"messages": [{"role": "user", "content": query}]})
        return message_text(result["messages"][-1])

    if checkpointer is True:
        checkpointer = InMemorySaver()
    elif checkpointer is False:
        checkpointer = None

    return create_agent(
        model,
        tools=[ask_knowledge_base, search_web],
        system_prompt=ORCHESTRATOR_SYSTEM_PROMPT,
        checkpointer=checkpointer,
        name="orchestrator",
    )


def make_graph() -> CompiledStateGraph:
    """Factory for `langgraph dev` / LangGraph Studio (platform supplies persistence)."""
    return build_orchestrator(checkpointer=None)
