"""AgentClient auth: the LiteLLM key reaches the card fetch and the JSON-RPC client (no network)."""

from __future__ import annotations

import asyncio

import pytest

from backend import agent_client
from backend.agent_client import AgentClient, AgentUnavailableError


def _capture(monkeypatch) -> dict:
    seen: dict = {}

    async def fake_create_client(url, client_config=None, resolver_http_kwargs=None, **kwargs):
        seen.update(
            url=url,
            rpc_auth=client_config.httpx_client.headers.get("Authorization"),
            card_kwargs=resolver_http_kwargs,
        )
        raise agent_client.httpx.ConnectError("stop here")

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)
    return seen


async def _drain(client: AgentClient) -> None:
    async for _ in client.stream("hi", "ctx"):
        pass


def test_api_key_is_sent_to_gateway(monkeypatch):
    seen = _capture(monkeypatch)
    client = AgentClient("http://litellm:4000/a2a/nimbus-assistant", api_key="sk-1")
    with pytest.raises(AgentUnavailableError):
        asyncio.run(_drain(client))
    assert seen["url"] == "http://litellm:4000/a2a/nimbus-assistant"
    assert seen["rpc_auth"] == "Bearer sk-1"
    assert seen["card_kwargs"] == {"headers": {"Authorization": "Bearer sk-1"}}


def test_no_api_key_sends_no_auth(monkeypatch):
    seen = _capture(monkeypatch)
    with pytest.raises(AgentUnavailableError):
        asyncio.run(_drain(AgentClient("http://agent-service:9999")))
    assert seen["rpc_auth"] is None and seen["card_kwargs"] is None


def _task_client(monkeypatch, state, artifact_text="", status_text=""):
    from a2a.helpers import new_text_artifact, new_text_message
    from a2a.types import Role, StreamResponse, Task, TaskStatus

    status = TaskStatus(state=state)
    if status_text:
        status.message.CopyFrom(new_text_message(status_text, role=Role.ROLE_AGENT))
    task = Task(id="t1", context_id="ctx", status=status)
    if artifact_text:
        task.artifacts.append(new_text_artifact(name="answer", text=artifact_text))

    class FakeClient:
        async def send_message(self, request, context=None):
            yield StreamResponse(task=task)

    async def fake_create_client(url, **kwargs):
        return FakeClient()

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)


def test_single_final_task_is_answered(monkeypatch):
    from a2a.types import TaskState

    _task_client(monkeypatch, TaskState.TASK_STATE_COMPLETED, artifact_text="The CEO is Asha.")
    assert asyncio.run(AgentClient("http://gw").ask("q", "ctx")) == "The CEO is Asha."


def test_single_failed_task_raises(monkeypatch):
    from a2a.types import TaskState

    _task_client(monkeypatch, TaskState.TASK_STATE_FAILED, status_text="boom")
    with pytest.raises(AgentUnavailableError, match="boom"):
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))


def test_build_message_carries_identity_in_metadata():
    from backend.identity import Identity

    msg = agent_client._build_message("hi", "ctx", Identity("acme", "u1"))
    assert dict(msg.metadata) == {"tenant_id": "acme", "user_id": "u1"}
    assert msg.context_id == "ctx"
    assert not agent_client._build_message("hi", "ctx").HasField("metadata")


def test_single_rejected_task_raises_rejected(monkeypatch):
    from a2a.types import TaskState

    from backend.agent_client import AgentRejectedError

    _task_client(monkeypatch, TaskState.TASK_STATE_REJECTED, status_text="Sorry, no.")
    with pytest.raises(AgentRejectedError, match="Sorry, no."):
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))


def test_streamed_rejection_raises_rejected_with_default_text(monkeypatch):
    from a2a.types import StreamResponse, TaskState, TaskStatus, TaskStatusUpdateEvent

    from backend.agent_client import REFUSAL, AgentRejectedError

    class FakeClient:
        async def send_message(self, request, context=None):
            update = TaskStatusUpdateEvent(
                task_id="t1",
                context_id="ctx",
                status=TaskStatus(state=TaskState.TASK_STATE_REJECTED),
            )
            yield StreamResponse(status_update=update)

    async def fake_create_client(url, **kwargs):
        return FakeClient()

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)
    with pytest.raises(AgentRejectedError) as info:
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))
    assert str(info.value) == REFUSAL
