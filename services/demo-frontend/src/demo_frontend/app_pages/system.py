"""Service health and the agent card (with its examples as one-click prompts)."""

import streamlit as st

from demo_frontend import ui
from demo_frontend.backend_client import BackendError
from demo_frontend.gateway import GatewayError

clients = ui.get_clients()
settings = clients.settings

with st.container(horizontal=True, vertical_alignment="center"):
    st.caption("Checked on every visit.")
    st.button("Refresh", icon=":material/refresh:", key="system_refresh")


def _tile(name: str, target: str, check) -> object:
    """Bordered tile with a green or red badge. Returns the check's result (None on failure)."""
    with st.container(border=True, height="stretch"):
        st.markdown(f"**{name}**")
        try:
            result = check()
        except (BackendError, GatewayError) as exc:
            st.badge("Unavailable", icon=":material/error:", color="red")
            st.caption(str(exc)[:200])
            return None
        st.badge("Healthy", icon=":material/check_circle:", color="green")
        st.caption(target)
        return result


with st.container(horizontal=True):
    _tile("Backend", f"{clients.backend.base_url}/health", clients.backend.health)
    _tile(
        "LiteLLM gateway", f"{settings.litellm_base_url}/health/liveliness", clients.gateway.health
    )
    card = _tile("Agent card", clients.gateway.agent_card_url(), clients.gateway.agent_card)

if not clients.gateway.has_key:
    st.warning(
        "No gateway key: set FRONTEND_LITELLM_API_KEY (or LITELLM_API_KEY for local runs). "
        "The Memory and Tools pages and the agent card need it.",
        icon=":material/key_off:",
    )

if card:
    st.subheader(card.get("name", "Agent"))
    st.markdown(card.get("description", ""))
    capabilities = card.get("capabilities") or {}
    with st.container(horizontal=True):
        st.badge(f"Version {card.get('version', '?')}", color="gray")
        st.badge(
            f"A2A {card.get('protocolVersion', card.get('protocol_version', '?'))}", color="gray"
        )
        if capabilities.get("streaming"):
            st.badge("Streaming", icon=":material/stream:", color="blue")
    for skill in card.get("skills") or []:
        with st.container(border=True):
            st.markdown(f"**{skill.get('name', skill.get('id', 'Skill'))}**")
            st.caption(skill.get("description", ""))
            for j, example in enumerate(skill.get("examples") or []):
                if st.button(
                    example,
                    icon=":material/send:",
                    key=f"try_{skill.get('id', 'skill')}_{j}",
                    help="Open the Chat page and send this prompt",
                ):
                    st.session_state.pending_prompt = example
                    st.switch_page(ui.CHAT_PAGE)
    with st.expander("Raw agent card", icon=":material/data_object:"):
        st.json(card)

with st.expander("Frontend configuration", icon=":material/settings:"):
    st.table(
        {
            "Backend": settings.backend_url,
            "LiteLLM gateway": settings.litellm_base_url,
            "Agent": settings.agent_name,
            "Gateway key": "set" if clients.gateway.has_key else "not set",
            "Request timeout": f"{settings.request_timeout:.0f} s",
        }
    )
