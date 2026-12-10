"""Adapters over the MCP servers: the knowledge-base retriever and the web-search tool.

Both are created lazily and stay injectable in the agent builders, so tests use fakes.
"""

from __future__ import annotations

from typing import Any

from fastmcp import Client
from langchain_core.documents import Document
from langchain_core.tools import StructuredTool


async def call_mcp_tool(url: Any, name: str, arguments: dict[str, Any]) -> Any:
    """Call one tool on an MCP server and return its structured data.

    ``url`` is the streamable-HTTP URL; tests may pass a FastMCP server instance instead.
    """
    async with Client(url) as client:
        result = await client.call_tool(name, arguments)
    return result.data


class McpRetriever:
    """Retriever backed by the knowledge-mcp ``search_knowledge_base`` tool."""

    def __init__(self, url: Any, k: int = 4) -> None:
        self._url = url
        self._k = k

    async def ainvoke(self, input: str, **kwargs: Any) -> list[Document]:
        chunks = await call_mcp_tool(
            self._url, "search_knowledge_base", {"query": input, "k": self._k}
        )
        return [
            Document(page_content=c["content"], metadata={"source": c.get("source", "unknown")})
            for c in chunks or []
        ]


def build_web_search_tool(url: Any, max_results: int = 5) -> StructuredTool:
    """LangChain tool backed by the web-search-mcp ``web_search`` tool."""

    async def web_search(query: str) -> str:
        """Search the public web for current information. Returns results with URLs."""
        results = await call_mcp_tool(
            url, "web_search", {"query": query, "max_results": max_results}
        )
        if not results:
            return "No results found."
        return "\n\n".join(f"{r['title']}\n{r['url']}\n{r['content']}" for r in results)

    return StructuredTool.from_function(coroutine=web_search, name="web_search")
