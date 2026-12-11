"""Offline tests: in-memory LangGraph store with a tiny fake embedding, no network, no database."""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from langgraph.store.memory import InMemoryStore

from memory_mcp.server import MAX_CONTENT_CHARS, MAX_K, build_server
from memory_mcp.store import admin_url, database_name

DIMS = 8


def fake_embed(texts: list[str]) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * DIMS
        for ch in t.lower():
            v[ord(ch) % DIMS] += 1.0
        out.append(v)
    return out


def make_store() -> InMemoryStore:
    return InMemoryStore(index={"dims": DIMS, "embed": fake_embed, "fields": ["content"]})


def call(server, name, **args):
    async def run():
        async with Client(server) as client:
            return (await client.call_tool(name, args)).data

    return asyncio.run(run())


def test_save_and_search_roundtrip():
    server = build_server(make_store())
    saved = call(server, "save_memory", tenant_id="t1", user_id="u1", content="Likes tea")
    assert saved["content"] == "Likes tea" and saved["kind"] == "fact"
    hits = call(server, "search_memories", tenant_id="t1", user_id="u1", query="tea")
    assert [h["id"] for h in hits] == [saved["id"]]
    assert hits[0]["content"] == "Likes tea"
    assert hits[0]["created_at"] and "score" in hits[0]


def test_dedupe_same_content():
    server = build_server(make_store())
    a = call(server, "save_memory", tenant_id="t1", user_id="u1", content="Likes tea")
    b = call(server, "save_memory", tenant_id="t1", user_id="u1", content="  likes   TEA ")
    assert a["id"] == b["id"]
    assert len(call(server, "list_memories", tenant_id="t1", user_id="u1")) == 1


def test_tenant_and_user_isolation():
    server = build_server(make_store())
    call(server, "save_memory", tenant_id="a", user_id="u1", content="secret of A")
    for tenant, user in (("b", "u1"), ("a", "u2")):
        assert call(server, "list_memories", tenant_id=tenant, user_id=user) == []
        assert call(server, "search_memories", tenant_id=tenant, user_id=user, query="secret") == []
    assert len(call(server, "list_memories", tenant_id="a", user_id="u1")) == 1


def test_delete_memory():
    server = build_server(make_store())
    saved = call(server, "save_memory", tenant_id="t", user_id="u", content="x")
    assert call(server, "delete_memory", tenant_id="t", user_id="u", memory_id=saved["id"]) == {
        "deleted": True
    }
    assert call(server, "delete_memory", tenant_id="t", user_id="u", memory_id=saved["id"]) == {
        "deleted": False
    }
    assert call(server, "list_memories", tenant_id="t", user_id="u") == []


def test_delete_cannot_cross_users():
    server = build_server(make_store())
    saved = call(server, "save_memory", tenant_id="t", user_id="u", content="x")
    out = call(server, "delete_memory", tenant_id="t", user_id="other", memory_id=saved["id"])
    assert out == {"deleted": False}
    assert len(call(server, "list_memories", tenant_id="t", user_id="u")) == 1


def test_forget_user():
    server = build_server(make_store())
    for i in range(3):
        call(server, "save_memory", tenant_id="t", user_id="u", content=f"m{i}")
    call(server, "save_memory", tenant_id="t", user_id="keep", content="m0")
    assert call(server, "forget_user", tenant_id="t", user_id="u") == {"deleted": 3}
    assert call(server, "list_memories", tenant_id="t", user_id="u") == []
    assert len(call(server, "list_memories", tenant_id="t", user_id="keep")) == 1


def test_list_newest_first_and_limit():
    server = build_server(make_store())
    for i in range(3):
        call(server, "save_memory", tenant_id="t", user_id="u", content=f"m{i}")
    items = call(server, "list_memories", tenant_id="t", user_id="u", limit=2)
    assert [m["content"] for m in items] == ["m2", "m1"]


@pytest.mark.parametrize("bad", ["", "a/b", "x" * 65, "sp ace"])
def test_invalid_ids_rejected(bad):
    server = build_server(make_store())
    with pytest.raises(ToolError):
        call(server, "save_memory", tenant_id=bad, user_id="u", content="x")
    with pytest.raises(ToolError):
        call(server, "list_memories", tenant_id="t", user_id=bad)


def test_content_validation():
    server = build_server(make_store())
    with pytest.raises(ToolError):
        call(
            server, "save_memory", tenant_id="t", user_id="u", content="x" * (MAX_CONTENT_CHARS + 1)
        )
    with pytest.raises(ToolError):
        call(server, "save_memory", tenant_id="t", user_id="u", content="   ")


def test_k_is_clamped():
    server = build_server(make_store())
    for i in range(MAX_K + 5):
        call(server, "save_memory", tenant_id="t", user_id="u", content=f"memory {i}")
    hits = call(server, "search_memories", tenant_id="t", user_id="u", query="memory", k=500)
    assert len(hits) == MAX_K
    hits = call(server, "search_memories", tenant_id="t", user_id="u", query="memory", k=-3)
    assert len(hits) == 1


def test_admin_url_and_database_name():
    url = "postgresql://postgres:postgres@localhost:5433/memorydb"
    assert database_name(url) == "memorydb"
    assert database_name(admin_url(url)) == "postgres"
    assert "localhost" in admin_url(url) and "5433" in admin_url(url)
