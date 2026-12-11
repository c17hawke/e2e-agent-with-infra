import json

import httpx
import pytest

from demo_frontend.backend_client import (
    BackendClient,
    BackendError,
    Identity,
    StreamEvent,
    parse_sse,
)

ALICE = Identity("dev", "alice")


def _client(handler) -> BackendClient:
    return BackendClient("http://backend", transport=httpx.MockTransport(handler))


def test_parse_sse_events_comments_and_trailing_event():
    lines = [
        ": keep-alive",
        "event: status",
        'data: {"text": "Thinking..."}',
        "",
        "event: answer",
        'data: {"text": "24 days"}',
        "",
        "event: done",
        'data: {"conversation_id": "c1"}',
    ]
    assert list(parse_sse(lines)) == [
        StreamEvent("status", {"text": "Thinking..."}),
        StreamEvent("answer", {"text": "24 days"}),
        StreamEvent("done", {"conversation_id": "c1"}),
    ]


def test_parse_sse_non_json_data():
    assert list(parse_sse(["data: hello", ""])) == [StreamEvent("message", {"text": "hello"})]


def test_identity_headers_skip_blank_values():
    assert ALICE.headers() == {"X-Tenant-Id": "dev", "X-User-Id": "alice"}
    assert Identity(" ", "").headers() == {}


def test_chat_sends_identity_and_conversation():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"answer": "hi", "conversation_id": "c1"})

    result = _client(handler).chat("hello", ALICE, "c1")
    assert result.answer == "hi" and result.conversation_id == "c1"
    assert seen["body"] == {"message": "hello", "conversation_id": "c1"}
    assert seen["headers"]["x-tenant-id"] == "dev"
    assert seen["headers"]["x-user-id"] == "alice"


def test_chat_new_conversation_omits_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"message": "hello"}
        return httpx.Response(200, json={"answer": "hi", "conversation_id": "new"})

    assert _client(handler).chat("hello", ALICE).conversation_id == "new"


@pytest.mark.parametrize(
    ("status", "body", "detail"),
    [
        (400, {"detail": "Invalid X-User-Id"}, "Invalid X-User-Id"),
        (
            422,
            {"detail": [{"loc": ["body", "message"], "msg": "too long"}]},
            "body.message: too long",
        ),
        (504, {"detail": "Agent timed out"}, "Agent timed out"),
    ],
)
def test_chat_errors(status, body, detail):
    client = _client(lambda request: httpx.Response(status, json=body))
    with pytest.raises(BackendError) as info:
        client.chat("x", ALICE)
    assert info.value.status == status
    assert info.value.detail == detail


def test_policy_block_carries_code():
    body = {"detail": "Sorry, I can't help with that request.", "code": "policy_blocked"}
    client = _client(lambda request: httpx.Response(422, json=body))
    with pytest.raises(BackendError) as info:
        client.chat("x", ALICE)
    assert info.value.blocked and info.value.code == "policy_blocked"
    assert info.value.detail == body["detail"]


def test_other_errors_are_not_blocks():
    client = _client(lambda request: httpx.Response(502, json={"detail": "down"}))
    with pytest.raises(BackendError) as info:
        client.chat("x", ALICE)
    assert not info.value.blocked and info.value.code is None


def test_network_error_has_no_status():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(BackendError) as info:
        _client(handler).health()
    assert info.value.status is None


def test_stream_chat_yields_events():
    body = (
        'event: status\ndata: {"text": "Calling ask_knowledge_base"}\n\n'
        'event: answer\ndata: {"text": "Lukas Brandt"}\n\n'
        'event: done\ndata: {"conversation_id": "c9"}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chat/stream"
        assert request.headers["x-user-id"] == "alice"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    events = list(_client(handler).stream_chat("Who is the CTO?", ALICE))
    assert [e.event for e in events] == ["status", "answer", "done"]
    assert events[1].data["text"] == "Lukas Brandt"


def test_stream_chat_http_error_raises():
    client = _client(lambda request: httpx.Response(400, json={"detail": "Invalid X-User-Id"}))
    with pytest.raises(BackendError) as info:
        list(client.stream_chat("x", Identity("dev", "bad id!")))
    assert info.value.status == 400
