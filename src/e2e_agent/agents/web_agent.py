"""Web-search agent: a LangChain v1 `create_agent` with the Tavily search tool."""

from __future__ import annotations

from collections.abc import Sequence

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from e2e_agent.llm import get_chat_model

WEB_SYSTEM_PROMPT = (
    "You are a web research agent. Use the tavily_search tool to find current, public "
    "information on the internet. Search before answering, prefer recent and authoritative "
    "sources, and finish with a concise answer followed by a 'Sources:' list of URLs."
)


def build_web_agent(
    model: BaseChatModel | None = None,
    tools: Sequence[BaseTool] | None = None,
) -> CompiledStateGraph:
    if model is None:
        model = get_chat_model("worker")
    if tools is None:
        from langchain_tavily import TavilySearch

        from e2e_agent.config import get_settings

        tools = [
            TavilySearch(
                max_results=5,
                topic="general",
                tavily_api_key=get_settings().tavily_api_key,
            )
        ]
    return create_agent(model, tools=list(tools), system_prompt=WEB_SYSTEM_PROMPT, name="web_agent")
