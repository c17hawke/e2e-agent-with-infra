"""MCP adapters tested against in-process FastMCP servers (no network)."""

from __future__ import annotations

import asyncio

from fastmcp import FastMCP

from agent_service.mcp_tools import McpRetriever, build_web_search_tool


def _knowledge_server() -> FastMCP:
    mcp = FastMCP("kb")

    @mcp.tool
    def search_knowledge_base(query: str, k: int = 4) -> list[dict[str, str]]:
        return [{"content": f"{query} (k={k})", "source": "faq.md"}]

    return mcp


def _web_server() -> FastMCP:
    mcp = FastMCP("web")

    @mcp.tool
    def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
        return [{"title": "T", "url": "https://x.dev", "content": f"{query}/{max_results}"}]

    return mcp


def test_retriever_returns_documents_with_source():
    docs = asyncio.run(McpRetriever(_knowledge_server(), k=2).ainvoke("pto"))
    assert len(docs) == 1
    assert docs[0].page_content == "pto (k=2)"
    assert docs[0].metadata == {"source": "faq.md"}


def test_web_tool_formats_results():
    tool = build_web_search_tool(_web_server(), max_results=3)
    assert tool.name == "web_search"
    text = asyncio.run(tool.ainvoke({"query": "langgraph"}))
    assert "https://x.dev" in text and "langgraph/3" in text
