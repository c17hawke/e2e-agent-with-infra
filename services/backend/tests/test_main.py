"""Offline tests: a fake agent client, no network, no agent service needed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.agent_client import (
    AgentAnswer,
    AgentEvent,
    AgentRejectedError,
    AgentTimeoutError,
    AgentUnavailableError,
)
from backend.identity import Identity
from backend.main import create_app

ANSWER = "The CTO is Lukas Brandt."


class FakeAgent:
    def __init__(self, error: Exception | None = None, metadata: dict | None = None):
        self.error = error
        self.metadata = metadata
        self.calls: list[tuple[str, str]] = []
        self.identities: list = []

    async def stream(self, message, context_id, identity=None):
        self.calls.append((message, context_id))
        self.identities.append(identity)
        if self.error:
            raise self.error
        yield AgentEvent("status", "Calling ask_knowledge_base")
        yield AgentEvent("answer", ANSWER, self.metadata)

    async def ask(self, message, context_id, identity=None):
        answer = AgentAnswer("")
        async for e in self.stream(message, context_id, identity):
            if e.kind == "answer":
                answer = AgentAnswer(e.text, e.provenance)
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


# --- AI-generated label and provenance on chat ------------------------------------------------


def _struct_roundtrip(metadata: dict) -> dict:
    """What the backend sees after A2A: protobuf Struct (numbers become floats) -> dict."""
    from google.protobuf.struct_pb2 import Struct

    from backend.agent_client import metadata_dict

    struct = Struct()
    struct.update(metadata)
    return metadata_dict(struct)


def test_chat_returns_ai_label_and_provenance(signer):
    record = signer.record(ANSWER)
    agent = FakeAgent(metadata=_struct_roundtrip({"provenance": record, "ai_generated": True}))
    r = TestClient(create_app(agent)).post("/chat", json={"message": "x"})
    assert r.status_code == 200
    assert r.headers["x-ai-generated"] == "true"
    body = r.json()
    assert body["ai_generated"] is True
    assert body["provenance"]["id"] == record["id"]
    assert body["provenance"]["version"] == 1
    assert body["provenance"]["signature"] == record["signature"]


def test_chat_without_provenance_from_older_agent():
    r = TestClient(create_app(FakeAgent())).post("/chat", json={"message": "x"})
    assert r.status_code == 200 and r.headers["x-ai-generated"] == "true"
    assert r.json()["ai_generated"] is True and r.json()["provenance"] is None


def test_stream_answer_event_carries_provenance(signer):
    import json

    record = signer.record(ANSWER)
    agent = FakeAgent(metadata={"provenance": record, "ai_generated": True})
    r = TestClient(create_app(agent)).post("/chat/stream", json={"message": "x"})
    assert r.headers["x-ai-generated"] == "true"
    block = r.text.split("event: answer\n", 1)[1].split("\n\n", 1)[0]
    data = json.loads(block.removeprefix("data: "))
    assert data["text"] == ANSWER and data["ai_generated"] is True
    assert data["provenance"]["sha256"] == record["sha256"]


def test_stream_answer_without_provenance():
    r = TestClient(create_app(FakeAgent())).post("/chat/stream", json={"message": "x"})
    assert '"ai_generated": true, "provenance": null' in r.text


# --- /export ----------------------------------------------------------------------------------


def _export(client, answer=ANSWER, provenance=None, fmt="md", **kwargs):
    body = {"answer": answer, "provenance": provenance, "format": fmt, **kwargs}
    return client.post("/export", json=body)


@pytest.fixture
def keyed(monkeypatch, signer):
    monkeypatch.setenv("PROVENANCE_PUBLIC_KEY", signer.public_key_b64)
    return TestClient(create_app(FakeAgent()))


def test_export_markdown_has_front_matter_and_footer(keyed, signer):
    record = signer.record(ANSWER)
    r = _export(keyed, provenance=record, title="CTO question")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.headers["x-ai-generated"] == "true"
    assert r.headers["content-disposition"] == 'attachment; filename="nimbus-answer-01234567.md"'
    text = r.text
    front, body = text.split("\n---\n", 1)
    assert front.startswith("---\n")
    for line in (
        "ai_generated: true",
        'generator: "nimbus-assistant"',
        f'provenance_id: "{record["id"]}"',
        f'sha256: "{record["sha256"]}"',
        f'signature: "{record["signature"]}"',
        'kid: "test-key"',
        'alg: "Ed25519"',
        'verification: "verified"',
        'title: "CTO question"',
        "trainedAlgorithmicMedia",
    ):
        assert line in front
    assert ANSWER in body
    assert body.rstrip().endswith(
        f"_AI-generated by Nimbus Assistant. Content may be inaccurate. "
        f"Provenance ID: {record['id']}_"
    )


def test_export_record_that_went_through_chat_still_verifies(keyed, signer):
    """The record survives Struct -> /chat JSON -> /export and its signature still checks."""
    record = signer.record(ANSWER)
    agent = FakeAgent(metadata=_struct_roundtrip({"provenance": record}))
    chat = TestClient(create_app(agent)).post("/chat", json={"message": "x"}).json()
    r = _export(keyed, answer=chat["answer"], provenance=chat["provenance"])
    assert r.status_code == 200 and 'verification: "verified"' in r.text


def test_export_pdf_has_xmp_and_info(keyed, signer):
    record = signer.record(ANSWER)
    answer = "# Heading\n\nThe **CTO** is Lukas \u2014 \u201cquoted\u201d \u2603 2024--2025.\n- one"
    record = signer.record(answer)
    r = _export(keyed, answer=answer, provenance=record, fmt="pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].endswith('nimbus-answer-01234567.pdf"')
    pdf = r.content
    assert pdf.startswith(b"%PDF")
    assert b"Iptc4xmpExt:DigitalSourceType" in pdf
    assert b"http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia" in pdf
    assert record["id"].encode() in pdf
    assert b'nimbus:Verification="verified"' in pdf


def test_export_docx_core_and_custom_properties(keyed, signer):
    import html
    import io
    import json
    import zipfile

    from docx import Document

    record = signer.record(ANSWER)
    r = _export(keyed, provenance=record, fmt="docx", title="CTO")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml"
    )
    doc = Document(io.BytesIO(r.content))
    core = doc.core_properties
    assert core.author == "Nimbus Assistant (AI)"
    assert core.title == "CTO"
    assert "AI-generated" in core.keywords
    assert core.category == "AI-generated"
    assert core.identifier == record["id"]
    assert record["id"] in core.comments and "verification verified" in core.comments
    assert any(ANSWER in p.text for p in doc.paragraphs)
    footer = doc.sections[0].footer.paragraphs[0].text
    assert footer.startswith("AI-generated by Nimbus Assistant") and record["id"] in footer
    custom = zipfile.ZipFile(io.BytesIO(r.content)).read("docProps/custom.xml").decode()
    assert 'name="AIGenerated"><vt:bool>true' in custom
    assert "trainedAlgorithmicMedia" in custom
    assert 'name="Verification"><vt:lpwstr>verified<' in custom
    stored = custom.split('name="ProvenanceRecord"><vt:lpwstr>', 1)[1].split("</vt:lpwstr>")[0]
    full = json.loads(html.unescape(stored))
    assert full["provenance"]["signature"] == record["signature"]


def test_export_tampered_answer_is_400(keyed, signer):
    record = signer.record(ANSWER)
    r = _export(keyed, answer=ANSWER + " (edited)", provenance=record, fmt="pdf")
    assert r.status_code == 400
    assert r.json() == {"detail": "Provenance check failed", "code": "provenance_invalid"}


def test_export_forged_signature_is_400(keyed, signer):
    record = signer.record(ANSWER)
    record["models"] = ["someone-else"]  # signed bytes no longer match
    assert _export(keyed, provenance=record).status_code == 400


def test_export_unsigned_record_renders_as_unsigned(keyed, signer):
    r = _export(keyed, provenance=signer.record(ANSWER, signed=False))
    assert r.status_code == 200 and 'verification: "unsigned"' in r.text
    assert "signature: null" in r.text


def test_export_signed_without_public_key_is_no_key(signer):
    client = TestClient(create_app(FakeAgent()))
    r = _export(client, provenance=signer.record(ANSWER), fmt="docx")
    assert r.status_code == 200


def test_export_without_provenance_is_still_labelled():
    r = _export(TestClient(create_app(FakeAgent())))
    assert r.status_code == 200 and r.headers["x-ai-generated"] == "true"
    assert "ai_generated: true" in r.text and 'verification: "missing"' in r.text


def test_export_validates_input():
    client = TestClient(create_app(FakeAgent()))
    assert _export(client, fmt="exe").status_code == 422
    assert _export(client, answer="").status_code == 422
    assert _export(client, answer="x" * 20001).status_code == 422


def test_export_requires_proxy_secret(monkeypatch, signer):
    client = _secured(monkeypatch, FakeAgent())
    body = {"answer": ANSWER, "format": "md"}
    assert client.post("/export", json=body).status_code == 401
    ok = client.post("/export", json=body, headers={"X-Proxy-Secret": "s3cret"})
    assert ok.status_code == 200
