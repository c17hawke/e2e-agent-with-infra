"""FastMCP server: exposes one narrow tool, `search_knowledge_base`, over pgvector.

Run with ``uv run knowledge-mcp``. MCP endpoint: ``/mcp`` (streamable HTTP); health: ``/health``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

MAX_K = 10


def build_server(get_store: Callable[[], Any] | None = None) -> FastMCP:
    """Build the MCP server. ``get_store`` is injectable (a factory returning a vector store)."""
    if get_store is None:
        from knowledge_mcp.vectorstore import get_vectorstore

        get_store = get_vectorstore

    mcp = FastMCP("knowledge-base")

    @mcp.tool
    def search_knowledge_base(query: str, k: int = 4) -> list[dict[str, str]]:
        """Semantic search over the Nimbus Robotics knowledge base.

        Args:
            query: A concise search query.
            k: Number of chunks to return (1 to 10).

        Returns:
            Chunks as ``{"content": ..., "source": <file name>}``.
        """
        k = max(1, min(k, MAX_K))
        docs = get_store().similarity_search(query, k=k)
        return [
            {"content": d.page_content, "source": d.metadata.get("source", "unknown")} for d in docs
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
