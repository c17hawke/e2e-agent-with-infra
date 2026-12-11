import httpx
import pytest
from fastmcp import FastMCP

from demo_frontend.backend_client import Identity
from demo_frontend.gateway import GatewayClient, GatewayError, match_tool_name

ALICE = Identity("dev", "alice")


def _memory_server(prefix: str = "") -> tuple[FastMCP, dict]:
    """In-process stand-in for memory-mcp; `prefix` mimics the gateway's tool-name prefix."""
    store: dict = {}
    mcp = FastMCP("memory")

    @mcp.tool(name=f"{prefix}save_memory")
    def save_memory(tenant_id: str, user_id: str, content: str, kind: str = "fact") -> dict:
        memory_id = f"m{len(store) + 1}"
        store[memory_id] = {"id": memory_id, "content": content, "kind": kind, "owner": user_id}
        return {"id": memory_id, "content": content, "kind": kind}

    @mcp.tool(name=f"{prefix}list_memories")
    def list_memories(tenant_id: str, user_id: str, limit: int = 20) -> list[dict]:
        return [m for m in store.values() if m["owner"] == user_id][:limit]

    @mcp.tool(name=f"{prefix}delete_memory")
    def delete_memory(tenant_id: str, user_id: str, memory_id: str) -> dict:
        return {"deleted": store.pop(memory_id, None) is not None}

    @mcp.tool(name=f"{prefix}forget_user")
    def forget_user(tenant_id: str, user_id: str) -> dict:
        ids = [k for k, m in store.items() if m["owner"] == user_id]
        for k in ids:
            del store[k]
        return {"deleted": len(ids)}

    return mcp, store


def test_match_tool_name():
    assert match_tool_name(["web_search"], "web_search") == "web_search"
    assert match_tool_name(["memory_mcp-save_memory"], "save_memory") == "memory_mcp-save_memory"
    with pytest.raises(LookupError):
        match_tool_name(["other"], "save_memory")


@pytest.mark.parametrize("prefix", ["", "memory_mcp-"])
def test_memory_roundtrip(prefix):
    server, _ = _memory_server(prefix)
    gateway = GatewayClient("http://gw", targets={"memory_mcp": server})

    saved = gateway.save_memory(ALICE, "Works in Rotterdam", "fact")
    assert saved["id"] == "m1"
    assert [m["content"] for m in gateway.list_memories(ALICE)] == ["Works in Rotterdam"]
    assert gateway.list_memories(Identity("dev", "bob")) == []
    assert gateway.delete_memory(ALICE, "m1") == {"deleted": True}
    gateway.save_memory(ALICE, "a")
    gateway.save_memory(ALICE, "b")
    assert gateway.forget_user(ALICE) == {"deleted": 2}


def test_knowledge_and_web_tools():
    kb = FastMCP("kb")

    @kb.tool
    def search_knowledge_base(query: str, k: int = 4) -> list[dict]:
        return [{"content": f"{query}:{k}", "source": "faq.md"}]

    web = FastMCP("web")

    @web.tool(name="web_search_mcp-web_search")
    def web_search(query: str, max_results: int = 5) -> list[dict]:
        return [{"title": "T", "url": "https://x", "content": query}][:max_results]

    gateway = GatewayClient("http://gw", targets={"knowledge_mcp": kb, "web_search_mcp": web})
    assert gateway.search_knowledge_base("pto", 2) == [{"content": "pto:2", "source": "faq.md"}]
    assert gateway.web_search("python", 1)[0]["content"] == "python"


def test_unknown_tool_is_a_gateway_error():
    gateway = GatewayClient("http://gw", targets={"memory_mcp": FastMCP("empty")})
    with pytest.raises(GatewayError, match="not found"):
        gateway.list_memories(ALICE)


def test_agent_card_and_health_over_http():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a2a/nimbus-assistant/.well-known/agent-card.json":
            assert request.headers["authorization"] == "Bearer sk-test"
            return httpx.Response(200, json={"name": "Nimbus Assistant", "skills": []})
        if request.url.path == "/health/liveliness":
            return httpx.Response(200, json="I'm alive!")
        return httpx.Response(404)

    gateway = GatewayClient(
        "http://gw/", api_key="sk-test", http_transport=httpx.MockTransport(handler)
    )
    assert gateway.has_key
    assert gateway.mcp_url("memory_mcp") == "http://gw/mcp/memory_mcp"
    assert gateway.agent_card()["name"] == "Nimbus Assistant"
    assert gateway.health() == "I'm alive!"


def test_agent_card_failure_is_a_gateway_error():
    gateway = GatewayClient(
        "http://gw", http_transport=httpx.MockTransport(lambda r: httpx.Response(401))
    )
    with pytest.raises(GatewayError):
        gateway.agent_card()
