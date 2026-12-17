"""Chat with the assistant through the backend (`/chat/stream` or `/chat`)."""

import time
import uuid

import streamlit as st

from demo_frontend import ui
from demo_frontend.backend_client import (
    EXPORT_FORMATS,
    POLICY_BLOCKED,
    BackendError,
    export_filename,
)
from demo_frontend.presets import CHAT_PROMPTS

clients = ui.get_clients()
identity = ui.current_identity()
chat = ui.current_chat()
messages = chat["messages"]


def _queue(text: str) -> None:
    st.session_state.pending_prompt = text


def _show_text(text: str) -> None:
    if len(text) > 600:  # e.g. the oversized-message preset
        st.markdown(text[:300] + " …")
        st.caption(f"{len(text):,} characters")
    else:
        st.markdown(text)


def _show_meta(msg: dict) -> None:
    parts = [f"{msg['seconds']} s", msg["mode"]]
    if msg.get("conversation_id"):
        parts.append(f"conversation `{msg['conversation_id'][:8]}…`")
    st.caption(" · ".join(parts))


def _ai_label(provenance: dict | None) -> str:
    """Caption that marks an answer as AI-generated, with its provenance id if any."""
    label = ":blue-badge[:material/smart_toy: AI] AI-generated"
    if not provenance or not provenance.get("id"):
        return f"{label} · no provenance record"
    signed = "signed" if provenance.get("signature") else "unsigned"
    return f"{label} · provenance `{str(provenance['id'])[:8]}` ({signed})"


def _exporter(answer: str, provenance: dict | None, fmt: str):
    """Deferred download data: the backend renders the file only when the button is clicked."""

    def fetch() -> bytes:
        content, _, _ = clients.backend.export(answer, provenance, fmt, identity)
        return content

    return fetch


def _show_ai_footer(msg: dict) -> None:
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(_ai_label(msg.get("provenance")))
        with st.popover(
            "Export", icon=":material/download:", type="tertiary", key=f"export_{msg['id']}"
        ):
            st.caption("Files carry the AI-generated label and provenance in their metadata.")
            for fmt, (label, mime) in EXPORT_FORMATS.items():
                st.download_button(
                    label,
                    data=_exporter(msg["content"], msg.get("provenance"), fmt),
                    file_name=export_filename(msg.get("provenance"), fmt),
                    mime=mime,
                    key=f"export_{msg['id']}_{fmt}",
                    on_click="ignore",
                    icon=":material/description:",
                    width="stretch",
                )


# --- Controls and pre-canned prompts -----------------------------------------------------------

with st.container(horizontal=True, vertical_alignment="center"):
    st.toggle(
        "Stream progress",
        key="stream_mode",
        value=True,
        help="On: POST /chat/stream (SSE with status events). Off: POST /chat (one JSON reply).",
    )
    st.caption(f"Asking as **{identity.key}**")

with st.expander("Pre-canned prompts", icon=":material/bolt:", expanded=not messages):
    group_name = st.segmented_control(
        "Category",
        [g.name for g in CHAT_PROMPTS],
        default=CHAT_PROMPTS[0].name,
        key="prompt_group",
        label_visibility="collapsed",
    )
    group = next((g for g in CHAT_PROMPTS if g.name == group_name), CHAT_PROMPTS[0])
    st.caption(group.caption)
    with st.container(horizontal=True):
        for i, preset in enumerate(group.prompts):
            st.button(
                preset.label,
                icon=group.icon,
                key=f"preset_{group.name}_{i}",
                on_click=_queue,
                args=(preset.text,),
                help=preset.text[:200],
            )

# --- History -----------------------------------------------------------------------------------

for msg in messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            _show_text(msg["content"])
            continue
        if steps := msg.get("steps"):
            label = f"{len(steps)} step{'s' if len(steps) != 1 else ''} in {msg['seconds']} s"
            with st.status(label, type="compact", state="complete"):
                for step in steps:
                    with st.status(step["label"], type="step", state="complete"):
                        st.caption(step["detail"])
        if msg.get("blocked"):
            st.warning(msg["content"], title="Request declined", icon=":material/block:")
        elif msg.get("error"):
            st.error(msg["content"], title=msg["error"], icon=":material/error:")
        else:
            st.markdown(msg["content"])
            _show_ai_footer(msg)
        _show_meta(msg)

# --- New turn ----------------------------------------------------------------------------------


def _stream_reply(prompt: str) -> dict:
    steps: list[dict] = []
    answer, error, blocked = "", None, False
    provenance = None
    start = time.monotonic()
    with st.status(":shimmer[Thinking]", type="compact", expanded=True) as thinking:
        try:
            for event in clients.backend.stream_chat(prompt, identity, chat["conversation_id"]):
                elapsed = time.monotonic() - start
                if event.event == "status":
                    label = event.data.get("text") or "Working"
                    steps.append({"label": label, "detail": f"+{elapsed:.1f} s"})
                    thinking.status(label, type="step", state="complete").caption(
                        f"+{elapsed:.1f} s"
                    )
                elif event.event == "answer":
                    answer = event.data.get("text", "")
                    provenance = event.data.get("provenance")
                elif event.event == "done":
                    chat["conversation_id"] = event.data.get("conversation_id")
                elif event.event == "error":
                    error = f"Agent error {event.data.get('status', '')}".strip()
                    answer = str(event.data.get("detail", "The agent failed."))
                    blocked = event.data.get("code") == POLICY_BLOCKED
        except BackendError as exc:
            error, answer = f"Backend error {exc.status or '(unreachable)'}", exc.detail
            blocked = exc.blocked
        seconds = round(time.monotonic() - start, 1)
        outcome = "Declined" if blocked else "Failed" if error else "Answered"
        thinking.update(
            label=f"{outcome} in {seconds} s",
            state="error" if error and not blocked else "complete",
            expanded=False,
        )
    return {
        "content": answer or "(empty answer)",
        "error": error,
        "blocked": blocked,
        "steps": steps,
        "seconds": seconds,
        "mode": "stream",
        "provenance": provenance,
    }


def _blocking_reply(prompt: str) -> dict:
    start = time.monotonic()
    try:
        with st.spinner("Waiting for POST /chat …"):
            result = clients.backend.chat(prompt, identity, chat["conversation_id"])
        chat["conversation_id"] = result.conversation_id
        content, error, blocked = result.answer, None, False
        provenance = result.provenance
    except BackendError as exc:
        provenance = None
        content, error = exc.detail, f"Backend error {exc.status or '(unreachable)'}"
        blocked = exc.blocked
    seconds = round(time.monotonic() - start, 1)
    return {
        "content": content,
        "error": error,
        "blocked": blocked,
        "steps": [],
        "seconds": seconds,
        "mode": "blocking",
        "provenance": provenance,
    }


prompt = st.chat_input(f"Ask as {identity.key}", submit_mode="disable")
if not prompt:
    prompt = st.session_state.pop("pending_prompt", None)

if prompt:
    messages.append({"id": uuid.uuid4().hex, "role": "user", "content": prompt})
    if not chat["title"]:
        chat["title"] = prompt[:48]
    with st.chat_message("user"):
        _show_text(prompt)
    with st.chat_message("assistant"):
        reply = _stream_reply(prompt) if st.session_state.stream_mode else _blocking_reply(prompt)
    reply.update(id=uuid.uuid4().hex, role="assistant", conversation_id=chat["conversation_id"])
    messages.append(reply)
    st.rerun()  # redraw from history so the sidebar shows the conversation id and title
