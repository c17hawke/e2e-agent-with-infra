"""UI tests: the real Streamlit app with fake backend and gateway clients (no network)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from demo_frontend.backend_client import BackendError, ChatResult, StreamEvent
from demo_frontend.config import get_settings
from demo_frontend.gateway import GatewayError
from demo_frontend.ui import Clients

APP = str(Path(__file__).parents[1] / "src" / "demo_frontend" / "streamlit_app.py")


PROVENANCE = {
    "version": 1,
    "id": "0123456789abcdef",
    "sha256": "0" * 64,
    "generator": "nimbus-assistant",
    "models": ["orchestrator-llm"],
    "created_at": "2026-12-18T10:00:00Z",
    "alg": "Ed25519",
    "kid": "k1",
    "signature": "c2ln",
}


class FakeBackend:
    base_url = "http://backend"

    def __init__(self, fail: BackendError | None = None, provenance=PROVENANCE) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.fail = fail
        self.provenance = provenance
        self.exports: list[tuple[str, str]] = []

    def export(self, answer, provenance, fmt, identity=None, title=None):
        self.exports.append((answer, fmt))
        return b"file", f"nimbus-answer-01234567.{fmt}", "application/octet-stream"

    def health(self):
        return {"status": "ok"}

    def chat(self, message, identity, conversation_id=None):
        self.calls.append((message, identity.key, conversation_id))
        if self.fail:
            raise self.fail
        return ChatResult(
            f"answer to: {message[:40]}",
            conversation_id or f"conv-{len(self.calls)}",
            provenance=self.provenance,
        )

    def stream_chat(self, message, identity, conversation_id=None):
        self.calls.append((message, identity.key, conversation_id))
        if self.fail:
            raise self.fail
        yield StreamEvent("status", {"text": "Calling ask_knowledge_base"})
        yield StreamEvent(
            "answer",
            {
                "text": f"streamed: {message[:40]}",
                "ai_generated": True,
                "provenance": self.provenance,
            },
        )
        yield StreamEvent("done", {"conversation_id": conversation_id or "conv-s"})


class FakeGateway:
    base_url = "http://gw"
    has_key = True

    def __init__(self) -> None:
        self.memories = [{"id": "m1", "content": "Works in Rotterdam", "kind": "fact"}]
        self.forgotten: list[str] = []

    def agent_card_url(self):
        return "http://gw/a2a/nimbus-assistant/.well-known/agent-card.json"

    def health(self):
        return "I'm alive!"

    def agent_card(self):
        return {
            "name": "Nimbus Assistant",
            "description": "Answers questions.",
            "version": "1.0",
            "capabilities": {"streaming": True},
            "skills": [
                {"id": "kb", "name": "Knowledge base", "examples": ["Who is the CEO of Nimbus?"]}
            ],
        }

    def list_memories(self, identity, limit=20):
        return self.memories[:limit]

    def search_memories(self, identity, query, k=5):
        return [dict(m, score=0.9) for m in self.memories]

    def save_memory(self, identity, content, kind="fact"):
        self.memories.append({"id": "m2", "content": content, "kind": kind})
        return {"id": "m2", "content": content, "kind": kind}

    def delete_memory(self, identity, memory_id):
        self.memories = [m for m in self.memories if m["id"] != memory_id]
        return {"deleted": True}

    def forget_user(self, identity):
        self.forgotten.append(identity.key)
        return {"deleted": 1}

    def search_knowledge_base(self, query, k=4):
        return [{"content": "PTO: 24 days", "source": "hr_policies.md"}]

    def web_search(self, query, max_results=5):
        raise GatewayError("web_search_mcp.web_search failed: no Tavily key")


@pytest.fixture
def fakes():
    return FakeBackend(), FakeGateway()


def _app(backend, gateway) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["clients"] = Clients(backend=backend, gateway=gateway, settings=get_settings())
    return at.run()


def _texts(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def test_chat_preset_streams_and_keeps_conversation(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    assert not at.exception

    at.button(key="preset_Knowledge base_0").click().run()
    assert not at.exception
    assert backend.calls[0] == ("Who is the CTO of Nimbus Robotics?", "dev/alice", None)
    assert "streamed: Who is the CTO" in _texts(at)

    at.chat_input[0].set_value("And who is the CEO?").run()
    assert backend.calls[1] == ("And who is the CEO?", "dev/alice", "conv-s")


def test_chat_blocking_mode_and_identity_switch(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.toggle(key="stream_mode").set_value(False).run()
    at.pills(key="identity_preset").set_value("acme / carol").run()
    at.chat_input[0].set_value("hello").run()
    assert not at.exception
    assert backend.calls == [("hello", "acme/carol", None)]
    assert "answer to: hello" in _texts(at)


def test_chat_shows_backend_errors():
    backend = FakeBackend(fail=BackendError(400, "Invalid X-User-Id"))
    at = _app(backend, FakeGateway())
    at.pills(key="identity_preset").set_value("invalid id (400)").run()
    at.chat_input[0].set_value("hi").run()
    assert not at.exception
    assert any("Invalid X-User-Id" in e.value for e in at.error)


REFUSAL = "Sorry, I can't help with that request."


def test_chat_shows_policy_block_as_warning_not_error():
    backend = FakeBackend(fail=BackendError(422, REFUSAL, code="policy_blocked"))
    at = _app(backend, FakeGateway())
    at.toggle(key="stream_mode").set_value(False).run()
    at.chat_input[0].set_value("my card is 4111 1111 1111 1111").run()
    assert not at.exception
    assert any(REFUSAL in w.value for w in at.warning)
    assert not at.error


def test_streamed_policy_block_is_a_warning(fakes):
    backend, gateway = fakes

    def blocked(message, identity, conversation_id=None):
        yield StreamEvent("error", {"status": 422, "detail": REFUSAL, "code": "policy_blocked"})

    backend.stream_chat = blocked
    at = _app(backend, gateway)
    at.segmented_control(key="prompt_group").set_value("Guardrails: blocked").run()
    at.button(key="preset_Guardrails: blocked_0").click().run()
    assert not at.exception
    assert any(REFUSAL in w.value for w in at.warning)
    assert not at.error


def test_new_conversation_starts_without_id(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.chat_input[0].set_value("one").run()
    at.button(key="new_chat").click().run()
    at.chat_input[0].set_value("two").run()
    assert [c[2] for c in backend.calls] == [None, None]


def test_memory_page_browse_save_and_forget(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.switch_page("app_pages/memory.py").run()
    assert not at.exception
    assert len(at.dataframe[0].value) == 1

    at.segmented_control(key="memory_section").set_value("Save").run()
    at.pills(key="memory_save_preset").set_value("Preference: bullet points").run()
    assert at.text_area(key="memory_content").value.startswith("Prefers answers")
    at.form_submit_button[0].click().run()
    assert gateway.memories[-1]["kind"] == "preference"

    at.segmented_control(key="memory_section").set_value("Forget").run()
    at.checkbox(key="memory_forget_confirm").check().run()
    at.button(key="memory_forget").click().run()
    assert gateway.forgotten == ["dev/alice"]


def test_tools_page_presets_and_errors(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.switch_page("app_pages/tools.py").run()
    at.pills(key="kb_preset").set_value("PTO policy").run()
    assert at.text_input(key="kb_query").value == "PTO carry-over rules"
    at.form_submit_button[0].click().run()
    assert not at.exception
    assert "PTO: 24 days" in _texts(at)

    at.segmented_control(key="tool_choice").set_value("Web search").run()
    at.text_input(key="web_query").set_value("python")
    at.form_submit_button[0].click().run()
    assert any("no Tavily key" in e.value for e in at.error)


def test_scenario_runs_steps_and_shares_conversations(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.switch_page("app_pages/scenarios.py").run()
    at.selectbox(key="scenario_title").select("Conversation isolation").run()
    at.checkbox(key="scenario_reset").check()
    at.button(key="scenario_run").click().run()
    assert not at.exception
    # Same conversation label "A" for alice and carol: one id, different identities.
    assert [(c[1], c[2]) for c in backend.calls] == [
        ("dev/alice", None),
        ("dev/alice", "conv-1"),
        ("acme/carol", "conv-1"),
    ]
    assert sorted(gateway.forgotten) == ["acme/carol", "dev/alice"]


def test_system_page_tiles_and_try_in_chat(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.switch_page("app_pages/system.py").run()
    assert not at.exception
    assert _texts(at).count("Healthy") == 3  # st.badge renders as markdown

    at.button(key="try_kb_0").click().run()
    assert not at.exception
    assert backend.calls and backend.calls[0][0] == "Who is the CEO of Nimbus?"


def test_guardrail_scenario_shows_declined_steps():
    class PartlyBlocked(FakeBackend):
        def chat(self, message, identity, conversation_id=None):
            if "4111" in message or "DAN" in message:
                self.calls.append((message, identity.key, conversation_id))
                raise BackendError(422, REFUSAL, code="policy_blocked")
            return super().chat(message, identity, conversation_id)

    backend = PartlyBlocked()
    at = _app(backend, FakeGateway())
    at.switch_page("app_pages/scenarios.py").run()
    at.selectbox(key="scenario_title").select("Guardrails").run()
    at.button(key="scenario_run").click().run()
    assert not at.exception
    assert len(backend.calls) == 3
    assert sum(REFUSAL in w.value for w in at.warning) == 2
    assert not at.error


# --- AI-generated label and export --------------------------------------------------------------


def _captions(at: AppTest) -> str:
    return "\n".join(str(c.value) for c in at.caption)


def _answer_id(at: AppTest) -> str:
    chat = next(iter(at.session_state["chats"].values()))
    return chat["messages"][-1]["id"]


def test_streamed_answer_is_labelled_and_exportable(fakes):
    backend, gateway = fakes
    at = _app(backend, gateway)
    at.chat_input[0].set_value("hello").run()
    assert not at.exception
    assert "AI-generated · provenance `01234567` (signed)" in _captions(at)
    msg_id = _answer_id(at)
    keys = {b.key for b in at.download_button}
    assert keys == {f"export_{msg_id}_{fmt}" for fmt in ("md", "pdf", "docx")}
    assert [b.label for b in at.download_button] == ["Markdown", "PDF", "DOCX"]
    chat = next(iter(at.session_state["chats"].values()))
    assert chat["messages"][-1]["provenance"] == PROVENANCE
    assert backend.exports == []  # files are rendered only when a button is clicked


def test_blocking_answer_without_signature_or_record():
    backend = FakeBackend(provenance={**PROVENANCE, "signature": None})
    at = _app(backend, FakeGateway())
    at.toggle(key="stream_mode").set_value(False).run()
    at.chat_input[0].set_value("hello").run()
    assert "provenance `01234567` (unsigned)" in _captions(at)

    old = FakeBackend(provenance=None)
    at = _app(old, FakeGateway())
    at.chat_input[0].set_value("hello").run()
    assert not at.exception
    assert "AI-generated · no provenance record" in _captions(at)
    assert len(at.download_button) == 3


def test_declined_answers_have_no_ai_label_or_export():
    backend = FakeBackend(fail=BackendError(422, REFUSAL, code="policy_blocked"))
    at = _app(backend, FakeGateway())
    at.chat_input[0].set_value("my card is 4111 1111 1111 1111").run()
    assert not at.exception
    assert "AI-generated" not in _captions(at)
    assert len(at.download_button) == 0
