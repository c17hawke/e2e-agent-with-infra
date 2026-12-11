"""Scripted multi-step demos that switch identity and conversation between steps."""

import time

import streamlit as st

from demo_frontend import ui
from demo_frontend.backend_client import BackendError
from demo_frontend.gateway import GatewayError
from demo_frontend.presets import IDENTITIES, SCENARIOS

clients = ui.get_clients()
st.session_state.setdefault("scenario_results", {})

st.caption(
    "Each scenario sends its steps to `POST /chat` in order. Steps with the same conversation "
    "label share one `conversation_id`, whatever the identity."
)

titles = [s.title for s in SCENARIOS]
title = st.selectbox("Scenario", titles, key="scenario_title")
scenario = next(s for s in SCENARIOS if s.title == title)
st.markdown(scenario.description)

st.dataframe(
    [
        {
            "#": i,
            "identity": IDENTITIES[step.identity].key,
            "conversation": step.conversation,
            "message": step.message,
            "expect": step.expect,
        }
        for i, step in enumerate(scenario.steps, 1)
    ],
    hide_index=True,
)

with st.container(horizontal=True, vertical_alignment="center"):
    reset = st.checkbox(
        "Forget these users' memories first",
        key="scenario_reset",
        help="Calls memory-mcp forget_user for each identity in the scenario, so earlier runs "
        "don't change the result.",
    )
    run = st.button(
        "Run scenario", type="primary", icon=":material/play_arrow:", key="scenario_run"
    )


def _render(index: int, record: dict) -> None:
    blocked = record.get("blocked", False)
    state = "error" if record["error"] and not blocked else "complete"
    label = f"{index}. {record['identity']} · conversation {record['conversation']}"
    with st.status(label, type="step", state=state, expanded=True):
        st.markdown(f"**Asked:** {record['message']}")
        if blocked:
            st.warning(record["answer"], title="Request declined", icon=":material/block:")
        elif record["error"]:
            st.error(record["answer"], title=record["error"], icon=":material/error:")
        else:
            st.markdown(f"**Answer:** {record['answer']}")
        st.caption(
            f"Expected: {record['expect']} · {record['seconds']} s · "
            f"`{(record['conversation_id'] or '')[:8]}`"
        )


if run:
    if reset:
        for label in {step.identity for step in scenario.steps}:
            identity = IDENTITIES[label]
            if identity.user_id == "anonymous":
                continue
            try:
                clients.gateway.forget_user(identity)
            except GatewayError as exc:
                st.warning(f"Could not reset {identity.key}: {exc}", icon=":material/warning:")
    conversations: dict[str, str] = {}
    records: list[dict] = []
    for i, step in enumerate(scenario.steps, 1):
        identity = IDENTITIES[step.identity]
        start = time.monotonic()
        with st.spinner(f"Step {i}: {identity.key} …"):
            try:
                result = clients.backend.chat(
                    step.message, identity, conversations.get(step.conversation)
                )
                conversations.setdefault(step.conversation, result.conversation_id)
                answer, error, blocked = result.answer, None, False
            except BackendError as exc:
                answer, error = exc.detail, f"Backend error {exc.status or '(unreachable)'}"
                blocked = exc.blocked
        record = {
            "identity": identity.key,
            "conversation": step.conversation,
            "conversation_id": conversations.get(step.conversation),
            "message": step.message,
            "expect": step.expect,
            "answer": answer,
            "error": error,
            "blocked": blocked,
            "seconds": round(time.monotonic() - start, 1),
        }
        records.append(record)
        _render(i, record)
    st.session_state.scenario_results[title] = records
elif records := st.session_state.scenario_results.get(title):
    st.caption("Last run")
    for i, record in enumerate(records, 1):
        _render(i, record)
