"""FastMCP server: exposes one tool, `web_search`, backed by Tavily.

Run with ``uv run web-search-mcp``. MCP endpoint: ``/mcp`` (streamable HTTP); health: ``/health``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

MAX_RESULTS = 10

SearchFn = Callable[[str, int], dict[str, Any]]


def _tavily_search() -> SearchFn:
    from langchain_tavily import TavilySearch

    from web_search_mcp.config import get_tavily_api_key

    tool = TavilySearch(topic="general", tavily_api_key=get_tavily_api_key())

    def search(query: str, max_results: int) -> dict[str, Any]:
        tool.max_results = max_results
        return tool.invoke({"query": query})

    return search


def build_server(search: SearchFn | None = None) -> FastMCP:
    """Build the MCP server. ``search`` is injectable: ``(query, max_results) -> Tavily dict``.

    The real Tavily client is created on the first call, so importing this module and
    building the server need no API key.
    """
    state: dict[str, SearchFn | None] = {"search": search}

    mcp = FastMCP("web-search")

    @mcp.tool
    def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
        """Search the public web for current information.

        Args:
            query: A complete, self-contained search query.
            max_results: Number of results to return (1 to 10).

        Returns:
            Results as ``{"title": ..., "url": ..., "content": ...}``.
        """
        max_results = max(1, min(max_results, MAX_RESULTS))
        if state["search"] is None:
            state["search"] = _tavily_search()
        raw = state["search"](query, max_results)
        return [
            {"title": r.get("title", ""), "url": r.get("url", ""), "content": r.get("content", "")}
            for r in raw.get("results", [])
        ]

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    return mcp


def main() -> None:
    build_server().run(
        transport="http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8000")),
        show_banner=False,
    )


if __name__ == "__main__":
    main()
