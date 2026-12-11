"""Client for the LiteLLM gateway: MCP tool calls, the A2A agent card and gateway health.

The backend only exposes chat, so the admin and tool-explorer pages call the MCP servers through
the gateway at `{LITELLM_BASE_URL}/mcp/<server>` (header `x-litellm-api-key`), like the agent
service does. The gateway may prefix tool names with the server name
(`memory_mcp-list_memories`); the real name is looked up once per server and cached.

`targets` maps a server name to anything a FastMCP `Client` accepts; tests pass in-process
FastMCP servers. `http_transport` replaces the network for the plain HTTP calls.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from demo_frontend.backend_client import Identity

MEMORY_MCP = "memory_mcp"
KNOWLEDGE_MCP = "knowledge_mcp"
WEB_SEARCH_MCP = "web_search_mcp"


class GatewayError(Exception):
    """The gateway, or the MCP server behind it, failed or is not reachable."""


def match_tool_name(available: list[str], name: str) -> str:
    """Return `name` or the gateway-prefixed variant of it (`<server><sep><name>`)."""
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


class GatewayClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        agent_name: str = "nimbus-assistant",
        targets: dict[str, Any] | None = None,
        http_transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.agent_name = agent_name
        self._api_key = api_key
        self._targets = targets or {}
        self._http_transport = http_transport
        self._timeout = timeout
        self._tool_names: dict[tuple[str, str], str] = {}

    @property
    def has_key(self) -> bool:
        return bool(self._api_key)

    def mcp_url(self, server: str) -> str:
        return f"{self.base_url}/mcp/{server}"

    def agent_card_url(self) -> str:
        return f"{self.base_url}/a2a/{self.agent_name}/.well-known/agent-card.json"

    # --- MCP -------------------------------------------------------------------------------

    def _target(self, server: str) -> Any:
        if server in self._targets:
            return self._targets[server]
        headers = {"x-litellm-api-key": f"Bearer {self._api_key}"} if self._api_key else None
        return StreamableHttpTransport(self.mcp_url(server), headers=headers)

    async def acall(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        try:
            async with Client(self._target(server), timeout=self._timeout) as client:
                key = (server, tool)
                if key not in self._tool_names:
                    tools = await client.list_tools()
                    self._tool_names[key] = match_tool_name([t.name for t in tools], tool)
                result = await client.call_tool(self._tool_names[key], arguments)
        except LookupError as exc:
            raise GatewayError(str(exc)) from exc
        except Exception as exc:  # transport, auth and tool errors all surface the same way
            raise GatewayError(f"{server}.{tool} failed: {exc}") from exc
        return _result_data(result)

    def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        """Synchronous wrapper for Streamlit scripts."""
        return asyncio.run(self.acall(server, tool, arguments))

    # memory-mcp: tenant and user are explicit arguments (the server trusts its caller).

    @staticmethod
    def _ids(identity: Identity) -> dict[str, str]:
        return {"tenant_id": identity.tenant_id, "user_id": identity.user_id}

    def list_memories(self, identity: Identity, limit: int = 20) -> list[dict[str, Any]]:
        return self.call(MEMORY_MCP, "list_memories", {**self._ids(identity), "limit": limit}) or []

    def search_memories(self, identity: Identity, query: str, k: int = 5) -> list[dict[str, Any]]:
        args = {**self._ids(identity), "query": query, "k": k}
        return self.call(MEMORY_MCP, "search_memories", args) or []

    def save_memory(self, identity: Identity, content: str, kind: str = "fact") -> dict[str, Any]:
        args = {**self._ids(identity), "content": content, "kind": kind}
        return self.call(MEMORY_MCP, "save_memory", args)

    def delete_memory(self, identity: Identity, memory_id: str) -> dict[str, Any]:
        args = {**self._ids(identity), "memory_id": memory_id}
        return self.call(MEMORY_MCP, "delete_memory", args)

    def forget_user(self, identity: Identity) -> dict[str, Any]:
        return self.call(MEMORY_MCP, "forget_user", self._ids(identity))

    # knowledge-mcp / web-search-mcp: the raw tools the agents use, without an LLM.

    def search_knowledge_base(self, query: str, k: int = 4) -> list[dict[str, Any]]:
        return self.call(KNOWLEDGE_MCP, "search_knowledge_base", {"query": query, "k": k}) or []

    def web_search(self, query: str, max_results: int = 5) -> list[dict[str, Any]]:
        args = {"query": query, "max_results": max_results}
        return self.call(WEB_SEARCH_MCP, "web_search", args) or []

    # --- Plain HTTP ------------------------------------------------------------------------

    def _http(self) -> httpx.Client:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.Client(headers=headers, timeout=10.0, transport=self._http_transport)

    def agent_card(self) -> dict[str, Any]:
        try:
            with self._http() as http:
                response = http.get(self.agent_card_url())
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GatewayError(f"agent card: {exc}") from exc

    def health(self) -> str:
        """LiteLLM liveness (`/health/liveliness`, no key needed)."""
        try:
            with self._http() as http:
                response = http.get(f"{self.base_url}/health/liveliness")
            response.raise_for_status()
            return response.text.strip().strip('"') or "ok"
        except httpx.HTTPError as exc:
            raise GatewayError(f"LiteLLM health: {exc}") from exc
