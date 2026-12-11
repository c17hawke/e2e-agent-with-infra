"""Web-search agent: a LangChain v1 `create_agent` with a web_search tool (web-search-mcp)."""

from __future__ import annotations

from collections.abc import Sequence

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from agent_service.llm import get_chat_model
from agent_service.prompts import (
    WEB_AGENT_SYSTEM,
    PromptProvider,
    get_prompt_provider,
    system_prompt_middleware,
)


def build_web_agent(
    model: BaseChatModel | None = None,
    tools: Sequence[BaseTool] | None = None,
    prompts: PromptProvider | None = None,
) -> CompiledStateGraph:
    if model is None:
        model = get_chat_model("worker")
    if prompts is None:
        prompts = get_prompt_provider()
    if tools is None:
        from agent_service.config import get_settings
        from agent_service.mcp_tools import build_web_search_tool

        settings = get_settings()
        tools = [build_web_search_tool(settings.web_search_mcp_url, headers=settings.mcp_headers)]
    return create_agent(
        model,
        tools=list(tools),
        middleware=[system_prompt_middleware(prompts, WEB_AGENT_SYSTEM)],
        name="web_agent",
    )
