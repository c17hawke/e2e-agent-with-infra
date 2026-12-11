"""Shared state and widgets: clients, identity, conversations and the sidebar."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import streamlit as st

from demo_frontend.backend_client import BackendClient, Identity
from demo_frontend.config import Settings, get_settings
from demo_frontend.gateway import GatewayClient
from demo_frontend.presets import DEFAULT_IDENTITY, IDENTITIES

CHAT_PAGE = "app_pages/chat.py"


@dataclass
class Clients:
    backend: Any  # BackendClient (or a test fake)
    gateway: Any  # GatewayClient (or a test fake)
    settings: Settings


@st.cache_resource
def _default_clients() -> Clients:
    settings = get_settings()
    return Clients(
        backend=BackendClient(settings.backend_url, timeout=settings.request_timeout),
        gateway=GatewayClient(
            settings.litellm_base_url, settings.litellm_api_key, settings.agent_name
        ),
        settings=settings,
    )


def get_clients() -> Clients:
    """Clients for this session. Tests put fakes in `st.session_state["clients"]`."""
    return st.session_state.get("clients") or _default_clients()


# --- Identity ----------------------------------------------------------------------------------


def _apply_identity_preset() -> None:
    label = st.session_state.get("identity_preset")
    if label in IDENTITIES:
        identity = IDENTITIES[label]
        st.session_state.tenant_id = identity.tenant_id
        st.session_state.user_id = identity.user_id


def init_state() -> None:
    if "tenant_id" not in st.session_state:
        default = IDENTITIES[DEFAULT_IDENTITY]
        st.session_state.tenant_id = default.tenant_id
        st.session_state.user_id = default.user_id
        st.session_state.identity_preset = DEFAULT_IDENTITY
    st.session_state.setdefault("chats", {})  # local id -> chat dict
    st.session_state.setdefault("open_chat", {})  # identity key -> local id


def current_identity() -> Identity:
    return Identity(st.session_state.tenant_id, st.session_state.user_id)


# --- Conversations -----------------------------------------------------------------------------
# A chat is {"identity", "conversation_id" (server id, None until the first answer), "title",
# "messages"}. The server keeps the real history; the frontend keeps what it has shown.


def _create_chat(identity: Identity, conversation_id: str | None = None, title: str = "") -> str:
    local_id = uuid.uuid4().hex
    st.session_state.chats[local_id] = {
        "identity": identity.key,
        "conversation_id": conversation_id,
        "title": title,
        "messages": [],
    }
    st.session_state.open_chat[identity.key] = local_id
    return local_id


def current_chat() -> dict[str, Any]:
    identity = current_identity()
    local_id = st.session_state.open_chat.get(identity.key)
    if local_id not in st.session_state.chats:
        local_id = _create_chat(identity)
    return st.session_state.chats[local_id]


def chats_for(identity: Identity) -> list[tuple[str, dict[str, Any]]]:
    return [(k, c) for k, c in st.session_state.chats.items() if c["identity"] == identity.key]


def new_chat() -> None:
    chat = current_chat()
    if chat["messages"] or chat["conversation_id"]:  # an empty chat stays open
        _create_chat(current_identity())


def open_chat(local_id: str) -> None:
    st.session_state.open_chat[current_identity().key] = local_id


def resume_chat() -> None:
    conversation_id = st.session_state.get("resume_id", "").strip()
    if conversation_id:
        _create_chat(current_identity(), conversation_id, title=f"Resumed {conversation_id[:8]}")
        st.session_state.resume_id = ""


# --- Widgets -----------------------------------------------------------------------------------


def preset_pills(label: str, presets: dict[str, Any], target_key: str, key: str) -> None:
    """Pills that copy the chosen preset's value into the widget with key `target_key`."""

    def _fill() -> None:
        choice = st.session_state.get(key)
        if choice in presets:
            st.session_state[target_key] = presets[choice]

    st.pills(label, list(presets), key=key, on_change=_fill)


def render_sidebar() -> None:
    clients = get_clients()
    settings = clients.settings
    with st.sidebar:
        st.subheader("Who is asking?", help="Sent as the X-Tenant-Id / X-User-Id headers.")
        st.pills(
            "Identity presets",
            list(IDENTITIES),
            key="identity_preset",
            on_change=_apply_identity_preset,
            label_visibility="collapsed",
        )
        with st.container(horizontal=True):
            st.text_input("Tenant", key="tenant_id")
            st.text_input("User", key="user_id")
        identity = current_identity()
        if identity.user_id == "anonymous":
            st.caption(":material/info: `anonymous` gets no long-term memory.")

        st.subheader("Conversation")
        chat = current_chat()
        st.caption(f"`{chat['conversation_id'] or 'new: id assigned by the backend'}`")
        st.button(
            "New conversation",
            icon=":material/edit_square:",
            width="stretch",
            key="new_chat",
            on_click=new_chat,
        )
        with st.container(gap=None):
            open_id = st.session_state.open_chat.get(identity.key)
            for local_id, item in reversed(chats_for(identity)):
                if not item["messages"] and not item["conversation_id"]:
                    continue
                title = item["title"] or "Untitled"
                st.button(
                    f"**{title}**" if local_id == open_id else title,
                    type="tertiary",
                    wrap=False,
                    key=f"chat_{local_id}",
                    on_click=open_chat,
                    args=(local_id,),
                    help=item["conversation_id"],
                )
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.text_input("Resume by id", key="resume_id", placeholder="conversation_id")
            st.button("Resume", icon=":material/history:", on_click=resume_chat)

        st.subheader("Links")
        st.markdown(
            f"- [Langfuse traces]({settings.langfuse_url})\n"
            f"- [LiteLLM admin UI]({settings.litellm_ui_url})\n"
            f"- [Backend API docs]({settings.backend_public_url}/docs)"
        )
