"""Offline tests: a fake vector store, no network, no database, no .env needed."""

from __future__ import annotations

import asyncio

from fastmcp import Client
from langchain_core.documents import Document

from knowledge_mcp.ingest import load_chunks
from knowledge_mcp.server import MAX_K, build_server


class FakeStore:
    def __init__(self):
        self.calls: list[tuple[str, int]] = []

    def similarity_search(self, query: str, k: int = 4):
        self.calls.append((query, k))
        return [Document("CEO is Asha Verma", metadata={"source": "company_overview.md"})]


def _call(server, **args):
    async def run():
        async with Client(server) as client:
            return await client.call_tool("search_knowledge_base", args)

    return asyncio.run(run())


def test_search_returns_content_and_source():
    store = FakeStore()
    result = _call(build_server(lambda: store), query="ceo", k=2)
    assert result.data == [{"content": "CEO is Asha Verma", "source": "company_overview.md"}]
    assert store.calls == [("ceo", 2)]


def test_k_is_clamped():
    store = FakeStore()
    _call(build_server(lambda: store), query="x", k=500)
    assert store.calls[0][1] == MAX_K


def test_corpus_chunks_have_sources():
    chunks = load_chunks()
    assert len(chunks) >= 5
    assert all(c.metadata["source"].endswith(".md") for c in chunks)
