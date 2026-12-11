"""FastMCP server: per-user long-term memory (save / search / list / delete / forget).

Run with ``uv run memory-mcp``. MCP endpoint: ``/mcp`` (streamable HTTP); health: ``/health``.

Memories live in a LangGraph store under the namespace
``("tenant", tenant_id, "user", user_id, "memories")``, which isolates tenants and users.
``tenant_id`` and ``user_id`` come from the calling service, never from end users.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from langgraph.store.base import BaseStore
from starlette.requests import Request
from starlette.responses import JSONResponse

MAX_CONTENT_CHARS = 2000
MAX_K = 20
MAX_LIST = 100
_PAGE = 100
_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

Kind = Literal["fact", "preference", "episode"]


def _check_id(label: str, value: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ToolError(f"Invalid {label}: use 1-64 characters from A-Z a-z 0-9 _ . -")
    return value


def namespace(tenant_id: str, user_id: str) -> tuple[str, ...]:
    """Store namespace for one user of one tenant (validates both ids)."""
    return (
        "tenant",
        _check_id("tenant_id", tenant_id),
        "user",
        _check_id("user_id", user_id),
        "memories",
    )


def memory_key(tenant_id: str, user_id: str, content: str) -> str:
    """Deterministic id from the normalized content, so saving a memory twice is a no-op."""
    normalized = " ".join(content.lower().split())
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{tenant_id}/{user_id}/{normalized}"))


def _present(item: Any) -> dict[str, Any]:
    out = {
        "id": item.key,
        "content": item.value.get("content", ""),
        "kind": item.value.get("kind", "fact"),
        "created_at": item.value.get("created_at", ""),
    }
    if getattr(item, "score", None) is not None:
        out["score"] = item.score
    return out


def build_server(store: BaseStore | None = None) -> FastMCP:
    """Build the MCP server. ``store`` is injectable; without one, the Postgres store is opened
    in the server lifespan (so importing / building has no side effects)."""
    holder: dict[str, BaseStore] = {}
    if store is not None:
        holder["store"] = store

    @asynccontextmanager
    async def lifespan(_: FastMCP):
        if "store" in holder:
            yield
            return
        from memory_mcp.store import open_store

        async with open_store() as opened:
            holder["store"] = opened
            try:
                yield
            finally:
                holder.pop("store", None)

    mcp = FastMCP("memory", lifespan=lifespan)

    def _store() -> BaseStore:
        if "store" not in holder:
            raise ToolError("Memory store is not available.")
        return holder["store"]

    @mcp.tool
    async def save_memory(
        tenant_id: str, user_id: str, content: str, kind: Kind = "fact"
    ) -> dict[str, str]:
        """Save one long-term memory about a user (idempotent: the same text is stored once).

        ``tenant_id`` and ``user_id`` are supplied by the calling service, not by end users.

        Args:
            tenant_id: Tenant the user belongs to.
            user_id: The user the memory is about.
            content: One short, self-contained statement (max 2000 characters).
            kind: "fact", "preference" or "episode".
        """
        ns = namespace(tenant_id, user_id)
        content = content.strip()
        if not content:
            raise ToolError("content must not be empty.")
        if len(content) > MAX_CONTENT_CHARS:
            raise ToolError(f"content is too long (max {MAX_CONTENT_CHARS} characters).")
        key = memory_key(tenant_id, user_id, content)
        s = _store()
        if await s.aget(ns, key) is None:
            value = {
                "content": content,
                "kind": kind,
                "created_at": datetime.now(UTC).isoformat(),
            }
            await s.aput(ns, key, value)
        return {"id": key, "content": content, "kind": kind}

    @mcp.tool
    async def search_memories(
        tenant_id: str, user_id: str, query: str, k: int = 5
    ) -> list[dict[str, Any]]:
        """Semantic search over one user's memories.

        ``tenant_id`` and ``user_id`` are supplied by the calling service, not by end users.

        Args:
            tenant_id: Tenant the user belongs to.
            user_id: The user whose memories to search.
            query: What to look for.
            k: Number of memories to return (1 to 20).

        Returns:
            ``[{id, content, kind, created_at, score}]``, best match first.
        """
        ns = namespace(tenant_id, user_id)
        k = max(1, min(k, MAX_K))
        items = await _store().asearch(ns, query=query, limit=k)
        return [_present(i) for i in items]

    @mcp.tool
    async def list_memories(tenant_id: str, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """List a user's memories, newest first.

        ``tenant_id`` and ``user_id`` are supplied by the calling service, not by end users.

        Args:
            tenant_id: Tenant the user belongs to.
            user_id: The user whose memories to list.
            limit: Maximum number of memories (1 to 100).
        """
        ns = namespace(tenant_id, user_id)
        limit = max(1, min(limit, MAX_LIST))
        s = _store()
        items: list[Any] = []
        offset = 0
        while True:
            page = await s.asearch(ns, limit=_PAGE, offset=offset)
            items.extend(page)
            if len(page) < _PAGE:
                break
            offset += _PAGE
        out = [_present(i) for i in items]
        out.sort(key=lambda m: m["created_at"], reverse=True)
        return out[:limit]

    @mcp.tool
    async def delete_memory(tenant_id: str, user_id: str, memory_id: str) -> dict[str, bool]:
        """Delete one memory by id.

        ``tenant_id`` and ``user_id`` are supplied by the calling service, not by end users.

        Args:
            tenant_id: Tenant the user belongs to.
            user_id: The user who owns the memory.
            memory_id: The ``id`` returned by save/search/list.

        Returns:
            ``{"deleted": true}`` if it existed, else ``false``.
        """
        ns = namespace(tenant_id, user_id)
        s = _store()
        if await s.aget(ns, memory_id) is None:
            return {"deleted": False}
        await s.adelete(ns, memory_id)
        return {"deleted": True}

    @mcp.tool
    async def forget_user(tenant_id: str, user_id: str) -> dict[str, int]:
        """Delete every memory of one user (right to be forgotten).

        ``tenant_id`` and ``user_id`` are supplied by the calling service, not by end users.

        Args:
            tenant_id: Tenant the user belongs to.
            user_id: The user to forget.

        Returns:
            ``{"deleted": <count>}``.
        """
        ns = namespace(tenant_id, user_id)
        s = _store()
        deleted = 0
        while True:
            page = await s.asearch(ns, limit=_PAGE)
            if not page:
                break
            for item in page:
                await s.adelete(ns, item.key)
            deleted += len(page)
        return {"deleted": deleted}

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    return mcp


def main() -> None:
    if sys.platform == "win32":  # local runs: async psycopg cannot use the Proactor loop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    build_server().run(
        transport="http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8000")),
        show_banner=False,
    )


if __name__ == "__main__":
    main()
