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

from agent_service.agents.rag_agent import build_rag_graph
from agent_service.agents.web_agent import build_web_agent
from agent_service.llm import get_chat_model, message_text
from agent_service.prompts import (
    ORCHESTRATOR_SYSTEM,
    PromptProvider,
    get_prompt_provider,
    system_prompt_middleware,
)


def build_orchestrator(
    model: BaseChatModel | None = None,
    rag_graph: CompiledStateGraph | None = None,
    web_agent: CompiledStateGraph | None = None,
    checkpointer: BaseCheckpointSaver | None | bool = True,
    prompts: PromptProvider | None = None,
) -> CompiledStateGraph:
    """Compile the orchestrator.

    ``checkpointer=True`` (default) attaches an in-memory checkpointer for multi-turn chat;
    pass ``None`` when a platform (e.g. ``langgraph dev``) provides persistence.
    """
    if model is None:
        model = get_chat_model("orchestrator")
    if prompts is None:
        prompts = get_prompt_provider()
    if rag_graph is None:
        rag_graph = build_rag_graph(prompts=prompts)
    if web_agent is None:
        web_agent = build_web_agent(prompts=prompts)

    @tool
    async def ask_knowledge_base(question: str) -> str:
        """Answer a question from the internal Nimbus Robotics knowledge base (RAG).

        Args:
            question: A complete, self-contained question about Nimbus Robotics.
        """
        result = await rag_graph.ainvoke({"question": question})
        sources = ", ".join(result.get("sources", [])) or "none"
        return f"{result['answer']}\n\n(Knowledge-base sources: {sources})"

    @tool
    async def search_web(query: str) -> str:
        """Search the public web for current information and return a sourced answer.

        Args:
            query: A complete, self-contained research question.
        """
        result = await web_agent.ainvoke({"messages": [{"role": "user", "content": query}]})
        return message_text(result["messages"][-1])

    if checkpointer is True:
        checkpointer = InMemorySaver()
    elif checkpointer is False:
        checkpointer = None

    return create_agent(
        model,
        tools=[ask_knowledge_base, search_web],
        middleware=[system_prompt_middleware(prompts, ORCHESTRATOR_SYSTEM)],
        checkpointer=checkpointer,
        name="orchestrator",
    )


def make_graph() -> CompiledStateGraph:
    """Factory for `langgraph dev` / LangGraph Studio (platform supplies persistence)."""
    return build_orchestrator(checkpointer=None)
