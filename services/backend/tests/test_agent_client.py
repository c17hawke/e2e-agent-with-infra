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


def _task_client(monkeypatch, state, artifact_text="", status_text="", metadata=None):
    from a2a.helpers import new_text_artifact, new_text_message
    from a2a.types import Role, StreamResponse, Task, TaskStatus

    status = TaskStatus(state=state)
    if status_text:
        status.message.CopyFrom(new_text_message(status_text, role=Role.ROLE_AGENT))
    task = Task(id="t1", context_id="ctx", status=status)
    if artifact_text:
        artifact = new_text_artifact(name="answer", text=artifact_text)
        if metadata:
            artifact.metadata.update(metadata)
        task.artifacts.append(artifact)

    class FakeClient:
        async def send_message(self, request, context=None):
            yield StreamResponse(task=task)

    async def fake_create_client(url, **kwargs):
        return FakeClient()

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)


def test_single_final_task_is_answered(monkeypatch):
    from a2a.types import TaskState

    _task_client(monkeypatch, TaskState.TASK_STATE_COMPLETED, artifact_text="The CEO is Asha.")
    answer = asyncio.run(AgentClient("http://gw").ask("q", "ctx"))
    assert answer.text == "The CEO is Asha."
    assert answer.provenance is None  # an older agent sends no metadata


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


# --- Provenance metadata on the answer artifact ----------------------------------------------


def test_single_final_task_carries_provenance(monkeypatch, signer):
    from a2a.types import TaskState

    text = "The CEO is Asha."
    record = signer.record(text)
    _task_client(
        monkeypatch,
        TaskState.TASK_STATE_COMPLETED,
        artifact_text=text,
        metadata={"provenance": record, "ai_generated": True},
    )
    answer = asyncio.run(AgentClient("http://gw").ask("q", "ctx"))
    assert answer.text == text
    assert answer.provenance is not None
    assert answer.provenance.id == record["id"]
    assert answer.provenance.version == 1  # Struct numbers arrive as floats
    assert answer.provenance.signature == record["signature"]


def test_streamed_artifact_update_carries_metadata(monkeypatch, signer):
    from a2a.helpers import new_text_artifact
    from a2a.types import StreamResponse, TaskArtifactUpdateEvent

    text = "Lukas Brandt."
    record = signer.record(text, signed=False)

    class FakeClient:
        async def send_message(self, request, context=None):
            artifact = new_text_artifact(name="answer", text=text)
            artifact.metadata.update({"provenance": record, "ai_generated": True})
            update = TaskArtifactUpdateEvent(task_id="t1", context_id="ctx", artifact=artifact)
            yield StreamResponse(artifact_update=update)

    async def fake_create_client(url, **kwargs):
        return FakeClient()

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)

    async def collect():
        return [e async for e in AgentClient("http://gw").stream("q", "ctx")]

    (event,) = asyncio.run(collect())
    assert event.kind == "answer" and event.text == text
    assert event.metadata["ai_generated"] is True
    assert event.provenance.sha256 == record["sha256"]
    assert event.provenance.signature is None


def test_metadata_dict_accepts_struct_dict_and_empty():
    from google.protobuf.struct_pb2 import Struct

    from backend.agent_client import metadata_dict

    struct = Struct()
    struct.update({"ai_generated": True, "provenance": {"id": "x", "models": ["a"]}})
    assert metadata_dict(struct) == {
        "ai_generated": True,
        "provenance": {"id": "x", "models": ["a"]},
    }
    assert metadata_dict({"a": 1}) == {"a": 1}
    assert metadata_dict(Struct()) is None
    assert metadata_dict(None) is None


def test_malformed_provenance_is_ignored():
    from backend.agent_client import AgentEvent

    assert AgentEvent("answer", "x", {"provenance": {"id": "no hash"}}).provenance is None
    assert AgentEvent("answer", "x", {"provenance": "nope"}).provenance is None
    assert AgentEvent("answer", "x").provenance is None


def _gateway_error_client(monkeypatch, exc: BaseException):
    class FakeClient:
        async def send_message(self, request, context=None):
            raise exc
            yield  # pragma: no cover

    async def fake_create_client(url, **kwargs):
        return FakeClient()

    monkeypatch.setattr(agent_client, "create_client", fake_create_client)


@pytest.mark.parametrize(
    "message",
    [
        "Content blocked: us_ssn pattern detected",
        "Blocked entity detected: US_SSN by Guardrail: input-pii-highrisk.",
        "Violated OpenAI moderation policy",
    ],
)
def test_gateway_guardrail_block_on_a2a_hop_is_a_generic_refusal(monkeypatch, caplog, message):
    from a2a.client import A2AClientError

    from backend.agent_client import REFUSAL, AgentRejectedError

    _gateway_error_client(monkeypatch, A2AClientError(f"HTTP Error 400: {message}"))
    with pytest.raises(AgentRejectedError) as info:
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))
    assert str(info.value) == REFUSAL  # the reason never reaches the client
    assert message in caplog.text  # ... only the log


def test_guardrail_block_found_in_wrapped_http_error(monkeypatch):
    from backend.agent_client import AgentRejectedError

    request = agent_client.httpx.Request("POST", "http://gw")
    response = agent_client.httpx.Response(
        400, request=request, text='{"error": {"message": "Violated OpenAI moderation policy"}}'
    )
    inner = agent_client.httpx.HTTPStatusError("400", request=request, response=response)
    try:
        raise RuntimeError("wrapped") from inner
    except RuntimeError as outer:
        wrapped = outer
    _gateway_error_client(monkeypatch, agent_client.httpx.HTTPError("x"))
    assert agent_client.guardrail_block_text(wrapped) is not None
    with pytest.raises(AgentRejectedError):
        _gateway_error_client(monkeypatch, inner)
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))


def test_other_gateway_errors_stay_unavailable(monkeypatch):
    from a2a.client import A2AClientError

    _gateway_error_client(monkeypatch, A2AClientError("HTTP Error 503: upstream down"))
    with pytest.raises(AgentUnavailableError):
        asyncio.run(AgentClient("http://gw").ask("q", "ctx"))
