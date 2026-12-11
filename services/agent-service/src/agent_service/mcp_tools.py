"""Adapters over the MCP servers: the knowledge-base retriever and the web-search tool.

In docker compose the servers are reached through the LiteLLM MCP gateway
(``{LITELLM_BASE_URL}/mcp/{server}`` with an ``x-litellm-api-key`` header). The gateway may
prefix tool names with the server name (``knowledge_mcp-search_knowledge_base``), so the real
name is looked up once per server and cached. Pointing the URL straight at a server also works.

Both adapters are created lazily and stay injectable in the agent builders, so tests use fakes.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from langchain_core.documents import Document
from langchain_core.tools import StructuredTool

from agent_service.guardrails import ToolResultBlocked, guardrail_block_reason

logger = logging.getLogger(__name__)

# What the model sees when a guardrail withholds web results (no reason: it is not for users).
WITHHELD = "Results withheld by content policy."

_tool_names: dict[tuple[Any, str], str] = {}


def _target(url: Any, headers: dict[str, str] | None) -> Any:
    if isinstance(url, str) and headers:
        return StreamableHttpTransport(url, headers=headers)
    return url  # a URL string, or (tests) a FastMCP server instance


def _cache_key(url: Any, name: str) -> tuple[Any, str]:
    return (url if isinstance(url, str) else id(url), name)


def match_tool_name(available: list[str], name: str) -> str:
    """Return ``name`` or the gateway-prefixed variant of it (``<server><sep><name>``)."""
    if name in available:
        return name
    prefixed = [t for t in available if t.endswith(name) and not t[-len(name) - 1].isalnum()]
    if len(prefixed) == 1:
        return prefixed[0]
    raise LookupError(f"MCP tool {name!r} not found (available: {sorted(available)})")


def _result_data(result: Any) -> Any:
    """Structured result, falling back to JSON in the text content (a gateway may drop it)."""
    if result.data is not None:
        return result.data
    for block in result.content or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return text
    return None


async def call_mcp_tool(
    url: Any, name: str, arguments: dict[str, Any], headers: dict[str, str] | None = None
) -> Any:
    """Call one tool on an MCP server and return its structured data.

    ``url`` is the streamable-HTTP URL; tests may pass a FastMCP server instance instead.
    Raises ``ToolResultBlocked`` when a gateway guardrail blocks the call or its result.
    """
    try:
        async with Client(_target(url, headers)) as client:
            key = _cache_key(url, name)
            if key not in _tool_names:
                tools = await client.list_tools()
                _tool_names[key] = match_tool_name([t.name for t in tools], name)
            result = await client.call_tool(_tool_names[key], arguments)
    except Exception as e:
        reason = guardrail_block_reason(e)
        if reason is None:
            raise
        raise ToolResultBlocked(reason) from e
    return _result_data(result)


class McpRetriever:
    """Retriever backed by the knowledge-mcp ``search_knowledge_base`` tool."""

    def __init__(self, url: Any, k: int = 4, headers: dict[str, str] | None = None) -> None:
        self._url = url
        self._k = k
        self._headers = headers

    async def ainvoke(self, input: str, **kwargs: Any) -> list[Document]:
        try:
            chunks = await call_mcp_tool(
                self._url, "search_knowledge_base", {"query": input, "k": self._k}, self._headers
            )
        except ToolResultBlocked as e:
            # Withhold the chunks; the RAG graph then answers "not found" instead of failing.
            logger.warning("Knowledge-base results blocked by guardrail: %s", e.reason)
            return []
        return [
            Document(page_content=c["content"], metadata={"source": c.get("source", "unknown")})
            for c in chunks or []
        ]


def build_web_search_tool(
    url: Any, max_results: int = 5, headers: dict[str, str] | None = None
) -> StructuredTool:
    """LangChain tool backed by the web-search-mcp ``web_search`` tool."""

    async def web_search(query: str) -> str:
        """Search the public web for current information. Returns results with URLs."""
        try:
            results = await call_mcp_tool(
                url, "web_search", {"query": query, "max_results": max_results}, headers
            )
        except ToolResultBlocked as e:
            logger.warning("Web results blocked by guardrail: %s", e.reason)
            return WITHHELD
        if not results:
            return "No results found."
        return "\n\n".join(f"{r['title']}\n{r['url']}\n{r['content']}" for r in results)

    return StructuredTool.from_function(coroutine=web_search, name="web_search")
