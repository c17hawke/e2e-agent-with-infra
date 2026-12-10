"""Offline tests: a fake search function, no network, no API key needed."""

from __future__ import annotations

import asyncio

from fastmcp import Client

from web_search_mcp.server import MAX_RESULTS, build_server


def _call(server, **args):
    async def run():
        async with Client(server) as client:
            return await client.call_tool("web_search", args)

    return asyncio.run(run())


def test_web_search_maps_results():
    calls = []

    def fake(query, max_results):
        calls.append((query, max_results))
        return {
            "results": [
                {
                    "title": "LangGraph 1.3",
                    "url": "https://x.dev/r",
                    "content": "Release",
                    "score": 1,
                }
            ]
        }

    result = _call(build_server(fake), query="langgraph release", max_results=3)
    assert result.data == [
        {"title": "LangGraph 1.3", "url": "https://x.dev/r", "content": "Release"}
    ]
    assert calls == [("langgraph release", 3)]


def test_max_results_is_clamped_and_empty_is_ok():
    calls = []

    def fake(query, max_results):
        calls.append(max_results)
        return {}

    assert _call(build_server(fake), query="q", max_results=99).data == []
    assert calls == [MAX_RESULTS]
