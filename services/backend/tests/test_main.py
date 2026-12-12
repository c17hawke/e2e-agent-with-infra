"""Offline tests: a fake agent client, no network, no agent service needed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.agent_client import (
    AgentEvent,
    AgentRejectedError,
    AgentTimeoutError,
    AgentUnavailableError,
)
from backend.identity import Identity
from backend.main import create_app


class FakeAgent:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[str, str]] = []
        self.identities: list = []

    async def stream(self, message, context_id, identity=None):
        self.calls.append((message, context_id))
        self.identities.append(identity)
        if self.error:
            raise self.error
        yield AgentEvent("status", "Calling ask_knowledge_base")
        yield AgentEvent("answer", "The CTO is Lukas Brandt.")

    async def ask(self, message, context_id, identity=None):
        answer = ""
        async for e in self.stream(message, context_id, identity):
            if e.kind == "answer":
                answer = e.text
        return answer


def test_chat_returns_answer_and_new_conversation_id():
    agent = FakeAgent()
    r = TestClient(create_app(agent)).post("/chat", json={"message": "Who is the CTO?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "The CTO is Lukas Brandt."
    assert body["conversation_id"] and agent.calls[0][1] == body["conversation_id"]


def test_chat_reuses_conversation_id():
    agent = FakeAgent()
    r = TestClient(create_app(agent)).post("/chat", json={"message": "hi", "conversation_id": "c1"})
    assert r.json()["conversation_id"] == "c1"
    assert agent.calls == [("hi", "c1")]


def test_chat_validates_input():
    assert (
        TestClient(create_app(FakeAgent())).post("/chat", json={"message": ""}).status_code == 422
    )


def test_chat_maps_agent_errors():
    down = TestClient(create_app(FakeAgent(AgentUnavailableError("down"))))
    slow = TestClient(create_app(FakeAgent(AgentTimeoutError("slow"))))
    assert down.post("/chat", json={"message": "x"}).status_code == 502
    assert slow.post("/chat", json={"message": "x"}).status_code == 504


def test_stream_emits_status_answer_done():
    r = TestClient(create_app(FakeAgent())).post("/chat/stream", json={"message": "x"})
    assert r.headers["content-type"].startswith("text/event-stream")
    body = r.text
    assert body.index("event: status") < body.index("event: answer") < body.index("event: done")


def test_stream_reports_errors_as_event():
    r = TestClient(create_app(FakeAgent(AgentUnavailableError("down")))).post(
        "/chat/stream", json={"message": "x"}
    )
    assert "event: error" in r.text and "502" in r.text


def test_chat_maps_rejection_to_policy_blocked():
    client = TestClient(create_app(FakeAgent(AgentRejectedError("Sorry, I can't help."))))
    r = client.post("/chat", json={"message": "my card is 4111 1111 1111 1111"})
    assert r.status_code == 422
    assert r.json() == {"detail": "Sorry, I can't help.", "code": "policy_blocked"}


def test_stream_reports_rejection_as_policy_blocked_event():
    r = TestClient(create_app(FakeAgent(AgentRejectedError("Sorry.")))).post(
        "/chat/stream", json={"message": "x"}
    )
    assert "event: error" in r.text
    assert '{"status": 422, "detail": "Sorry.", "code": "policy_blocked"}' in r.text


def test_health():
    assert TestClient(create_app(FakeAgent())).get("/health").json() == {"status": "ok"}


def test_default_identity_without_headers():
    agent = FakeAgent()
    TestClient(create_app(agent)).post("/chat", json={"message": "x"})
    assert agent.identities == [Identity("dev", "anonymous")]


def test_identity_headers_are_passed_through():
    agent = FakeAgent()
    TestClient(create_app(agent)).post(
        "/chat", json={"message": "x"}, headers={"X-Tenant-Id": "acme", "X-User-Id": "u.1"}
    )
    assert agent.identities == [Identity("acme", "u.1")]


def test_blank_header_falls_back_to_default():
    agent = FakeAgent()
    TestClient(create_app(agent)).post(
        "/chat", json={"message": "x"}, headers={"X-Tenant-Id": "  ", "X-User-Id": "bob"}
    )
    assert agent.identities == [Identity("dev", "bob")]


def test_invalid_identity_header_is_400():
    agent = FakeAgent()
    client = TestClient(create_app(agent))
    for headers in ({"X-Tenant-Id": "bad id!"}, {"X-User-Id": "a" * 65}):
        r = client.post("/chat", json={"message": "x"}, headers=headers)
        assert r.status_code == 400
    assert agent.calls == []


def test_stream_passes_identity():
    agent = FakeAgent()
    TestClient(create_app(agent)).post(
        "/chat/stream", json={"message": "x"}, headers={"X-Tenant-Id": "acme", "X-User-Id": "u1"}
    )
    assert agent.identities == [Identity("acme", "u1")]


# --- Trusted proxy secret (TRUSTED_PROXY_SECRET) ---------------------------------------------


def _secured(monkeypatch, agent):
    monkeypatch.setenv("TRUSTED_PROXY_SECRET", "s3cret")
    return TestClient(create_app(agent))


def test_with_proxy_secret_identity_is_accepted(monkeypatch):
    agent = FakeAgent()
    headers = {"X-Proxy-Secret": "s3cret", "X-Tenant-Id": "acme", "X-User-Id": "alice"}
    r = _secured(monkeypatch, agent).post("/chat", json={"message": "x"}, headers=headers)
    assert r.status_code == 200
    assert agent.identities == [Identity("acme", "alice")]


@pytest.mark.parametrize("given", [None, "", "wrong"])
def test_without_matching_proxy_secret_is_401(monkeypatch, given):
    agent = FakeAgent()
    headers = {"X-Tenant-Id": "acme", "X-User-Id": "alice"}
    if given is not None:
        headers["X-Proxy-Secret"] = given
    client = _secured(monkeypatch, agent)
    assert client.post("/chat", json={"message": "x"}, headers=headers).status_code == 401
    assert client.post("/chat/stream", json={"message": "x"}, headers=headers).status_code == 401
    assert agent.calls == []  # the agent is never reached


def test_health_needs_no_proxy_secret(monkeypatch):
    assert _secured(monkeypatch, FakeAgent()).get("/health").status_code == 200
