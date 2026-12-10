"""Offline A2A tests: fake models, no network, no database, no .env needed."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from a2a.helpers import get_artifact_text, new_text_message
from a2a.types import Role, TaskState
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from starlette.testclient import TestClient

from agent_service.a2a.executor import OrchestratorExecutor
from agent_service.a2a.server import RPC_PATH, build_agent_card, build_app
from agent_service.agents.orchestrator import build_orchestrator


class ToolCallingFake(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class FakeQueue:
    def __init__(self):
        self.events = []

    async def enqueue_event(self, event):
        self.events.append(event)


class FakeRag:
    async def ainvoke(self, input):
        return {"answer": "The CEO is Asha Verma.", "sources": ["company.md"]}


def _agent(final="The CEO is Asha Verma."):
    model = ToolCallingFake(
        responses=[
            AIMessage(
                "",
                tool_calls=[
                    {"name": "ask_knowledge_base", "args": {"question": "CEO?"}, "id": "c1"}
                ],
            ),
            AIMessage(final),
        ]
    )
    return build_orchestrator(model=model, rag_graph=FakeRag(), web_agent=object())


def _context(text: str, context_id: str = "ctx-1"):
    message = new_text_message(text, role=Role.ROLE_USER, context_id=context_id)
    return SimpleNamespace(message=message, current_task=None, task_id="t1", context_id=context_id)


def test_executor_event_order_and_answer():
    queue = FakeQueue()
    asyncio.run(OrchestratorExecutor(_agent()).execute(_context("Who is the CEO?"), queue))

    kinds = [e.DESCRIPTOR.name for e in queue.events]
    assert kinds[0] == "Task"
    assert kinds[-1] == "TaskStatusUpdateEvent"
    assert queue.events[-1].status.state == TaskState.TASK_STATE_COMPLETED
    artifacts = [e for e in queue.events if e.DESCRIPTOR.name == "TaskArtifactUpdateEvent"]
    assert len(artifacts) == 1
    assert get_artifact_text(artifacts[0].artifact) == "The CEO is Asha Verma."
    texts = [
        e.status.message.parts[0].text
        for e in queue.events
        if e.DESCRIPTOR.name == "TaskStatusUpdateEvent"
    ]
    assert any("ask_knowledge_base" in t for t in texts)


def test_executor_failure_emits_failed():
    class Boom:
        def astream(self, *a, **k):
            raise RuntimeError("boom")

    queue = FakeQueue()
    asyncio.run(OrchestratorExecutor(Boom()).execute(_context("hi"), queue))
    assert queue.events[-1].status.state == TaskState.TASK_STATE_FAILED


def test_agent_card():
    card = build_agent_card("http://agent-service:9999/")
    assert card.supported_interfaces[0].protocol_binding == "JSONRPC"
    assert card.supported_interfaces[0].url == "http://agent-service:9999" + RPC_PATH
    assert {s.id for s in card.skills} == {"knowledge_base", "web_search"}


def test_app_serves_card_and_health():
    client = TestClient(build_app(agent=_agent(), public_url="http://x:9999"))
    assert client.get("/health").json() == {"status": "ok"}
    card = client.get("/.well-known/agent-card.json").json()
    assert card["name"] == "Nimbus Assistant"
