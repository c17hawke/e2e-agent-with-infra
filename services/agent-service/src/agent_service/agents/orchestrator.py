"""Orchestrator agent: routes questions to the RAG agent and/or the web agent.

Uses the "sub-agents as tools" pattern: each sub-agent is a compiled LangGraph graph wrapped
in a tool that the orchestrator (`create_agent`) can call.

Memory:
- short-term: the checkpointer keeps each thread's messages (see ``checkpointer.py``); long
  threads are summarized by ``SummarizationMiddleware`` so the prompt stays bounded.
- long-term: optional ``memory_client`` (memory-mcp) adds per-user recall and the ``remember`` /
  ``recall`` tools (see ``memory.py``). The run's ``AgentContext`` says whose memory it is.
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from agent_service.agents.rag_agent import build_rag_graph
from agent_service.agents.web_agent import build_web_agent
from agent_service.context import AgentContext
from agent_service.llm import get_chat_model, message_text
from agent_service.memory import (
    MemoryClient,
    MemoryRecallMiddleware,
    build_memory_tools,
    get_memory_client,
)
from agent_service.prompts import (
    ORCHESTRATOR_MEMORY,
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
    memory_client: MemoryClient | None | bool = True,
    summary_model: BaseChatModel | None = None,
) -> CompiledStateGraph:
    """Compile the orchestrator.

    ``checkpointer=True`` (default) attaches an in-memory checkpointer for multi-turn chat;
    pass a saver from ``checkpointer.open_checkpointer`` for durable memory, or ``None`` when a
    platform (e.g. ``langgraph dev``) provides persistence.

    ``memory_client=True`` (default) uses memory-mcp when ``MEMORY_ENABLED`` is on; pass a client
    (tests: a fake) or ``False`` to turn long-term memory off.

    ``summary_model`` summarizes long threads; by default the worker model, or ``model`` when
    that was injected (tests).
    """
    if summary_model is None:
        summary_model = model if model is not None else get_chat_model("worker")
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
    if memory_client is True:
        memory_client = get_memory_client()
    elif memory_client is False:
        memory_client = None

    tools = [ask_knowledge_base, search_web]
    # Order matters: the first middleware wraps the others, so the base system prompt is set
    # before memory guidance and recalled memories are appended to it.
    middleware = [
        system_prompt_middleware(prompts, ORCHESTRATOR_SYSTEM),
        # Keep long threads within the context window: older turns become a summary.
        SummarizationMiddleware(summary_model, trigger=("tokens", 6000), keep=("messages", 20)),
    ]
    if memory_client is not None:
        tools += build_memory_tools(memory_client)
        middleware.append(
            MemoryRecallMiddleware(
                memory_client, guidance=lambda: prompts.get(ORCHESTRATOR_MEMORY).format()
            )
        )

    return create_agent(
        model,
        tools=tools,
        middleware=middleware,
        context_schema=AgentContext,
        checkpointer=checkpointer,
        name="orchestrator",
    )


def make_graph() -> CompiledStateGraph:
    """Factory for `langgraph dev` / LangGraph Studio (platform supplies persistence)."""
    return build_orchestrator(checkpointer=None, memory_client=False)
