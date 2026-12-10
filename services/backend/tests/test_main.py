"""Offline tests: a fake agent client, no network, no agent service needed."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.agent_client import AgentEvent, AgentTimeoutError, AgentUnavailableError
from backend.main import create_app


class FakeAgent:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def stream(self, message, context_id):
        self.calls.append((message, context_id))
        if self.error:
            raise self.error
        yield AgentEvent("status", "Calling ask_knowledge_base")
        yield AgentEvent("answer", "The CTO is Lukas Brandt.")

    async def ask(self, message, context_id):
        answer = ""
        async for e in self.stream(message, context_id):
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


def test_health():
    assert TestClient(create_app(FakeAgent())).get("/health").json() == {"status": "ok"}
