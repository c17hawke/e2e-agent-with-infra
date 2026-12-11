"""Long-term memories of the sidebar user, through memory-mcp on the LiteLLM gateway."""

import streamlit as st

from demo_frontend import ui
from demo_frontend.gateway import GatewayError
from demo_frontend.presets import MEMORY_KINDS, MEMORY_SAVE_PRESETS, MEMORY_SEARCH_PRESETS

clients = ui.get_clients()
gateway = clients.gateway
identity = ui.current_identity()

st.caption(
    f"Memories of **{identity.key}**, read and written directly through `/mcp/memory_mcp`. "
    "The agent itself only saves (`remember`) and searches (`recall`); listing, deleting and "
    "forgetting are admin actions."
)
if identity.user_id == "anonymous":
    st.info(
        "The agent never stores memories for `anonymous`, but this page can still show what "
        "is under that id.",
        icon=":material/info:",
    )

section = st.segmented_control(
    "Action",
    ["Browse", "Search", "Save", "Forget"],
    default="Browse",
    key="memory_section",
    label_visibility="collapsed",
)


def _table(rows: list[dict]) -> None:
    columns = ["content", "kind", "created_at", "score", "id"]
    shown = [{c: r.get(c) for c in columns if c in r} for r in rows]
    st.dataframe(shown, hide_index=True)


if section == "Browse":
    with st.container(horizontal=True, vertical_alignment="bottom"):
        limit = st.slider("Show the newest", 1, 100, 20, key="memory_limit")
        st.button("Refresh", icon=":material/refresh:")
    try:
        memories = gateway.list_memories(identity, limit)
    except GatewayError as exc:
        st.error(str(exc), title="Could not list memories", icon=":material/error:")
        memories = []
    if memories:
        _table(memories)
        options = {m["id"]: m["content"] for m in memories}
        with st.container(horizontal=True, vertical_alignment="bottom"):
            memory_id = st.selectbox(
                "Memory to delete",
                list(options),
                format_func=lambda i: options[i][:80],
                key="memory_delete_id",
            )
            if st.button("Delete", icon=":material/delete:", key="memory_delete"):
                try:
                    result = gateway.delete_memory(identity, memory_id)
                    st.toast(
                        "Deleted." if result.get("deleted") else "Nothing to delete.",
                        icon=":material/delete:",
                    )
                    st.rerun()
                except GatewayError as exc:
                    st.error(str(exc), title="Delete failed", icon=":material/error:")
    else:
        st.caption("No memories yet. Save one below, or ask the agent to remember something.")

elif section == "Search":
    ui.preset_pills(
        "Example queries", MEMORY_SEARCH_PRESETS, target_key="memory_query", key="memory_q_preset"
    )
    with st.form("memory_search"):
        query = st.text_input("Query", key="memory_query", placeholder="Semantic search")
        k = st.slider("Results", 1, 20, 5, key="memory_k")
        submitted = st.form_submit_button("Search", icon=":material/search:")
    if submitted and query.strip():
        try:
            results = gateway.search_memories(identity, query.strip(), k)
        except GatewayError as exc:
            st.error(str(exc), title="Search failed", icon=":material/error:")
        else:
            if results:
                _table(results)
            else:
                st.caption("No matching memories.")

elif section == "Save":
    st.session_state.setdefault("memory_kind", "fact")

    def _fill_save() -> None:
        choice = st.session_state.get("memory_save_preset")
        if choice in MEMORY_SAVE_PRESETS:
            st.session_state.memory_content, st.session_state.memory_kind = MEMORY_SAVE_PRESETS[
                choice
            ]

    st.pills("Examples", list(MEMORY_SAVE_PRESETS), key="memory_save_preset", on_change=_fill_save)
    with st.form("memory_save"):
        content = st.text_area("Memory", key="memory_content", placeholder="One short fact")
        kind = st.segmented_control("Kind", MEMORY_KINDS, key="memory_kind")
        submitted = st.form_submit_button("Save", icon=":material/save:")
    if submitted and content.strip():
        try:
            saved = gateway.save_memory(identity, content.strip(), kind or "fact")
        except GatewayError as exc:
            st.error(str(exc), title="Save failed", icon=":material/error:")
        else:
            st.success(f"Saved `{saved.get('id', '')}`.", icon=":material/check_circle:")

elif section == "Forget":
    st.warning(
        f"Deletes every long-term memory of **{identity.key}**. Conversations are not affected.",
        icon=":material/warning:",
    )
    confirm = st.checkbox("I understand this cannot be undone", key="memory_forget_confirm")
    if st.button("Forget this user", type="primary", disabled=not confirm, key="memory_forget"):
        try:
            result = gateway.forget_user(identity)
        except GatewayError as exc:
            st.error(str(exc), title="Forget failed", icon=":material/error:")
        else:
            st.success(f"Deleted {result.get('deleted', 0)} memories.", icon=":material/check:")
