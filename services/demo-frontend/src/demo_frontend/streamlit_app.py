"""Entry point: `uv run demo-frontend` (or `streamlit run src/demo_frontend/streamlit_app.py`)."""

import streamlit as st

from demo_frontend import ui

st.set_page_config(page_title="Nimbus assistant demo", page_icon=":material/smart_toy:")

ui.init_state()

page = st.navigation(
    [
        st.Page(
            ui.CHAT_PAGE,
            title="Chat",
            icon=":material/chat:",
            default=True,
            help="Talk to the Nimbus assistant through the backend, streamed or blocking, "
            "with pre-canned prompts for every capability.",
        ),
        st.Page(
            "app_pages/memory.py",
            title="Memory",
            icon=":material/psychology:",
            help="List, search, save, delete and forget the long-term memories of the "
            "current user (memory-mcp through the gateway).",
        ),
        st.Page(
            "app_pages/tools.py",
            title="Tools",
            icon=":material/build:",
            help="Call the knowledge-base and web-search MCP tools directly, without an LLM.",
        ),
        st.Page(
            "app_pages/scenarios.py",
            title="Scenarios",
            icon=":material/playlist_play:",
            help="Scripted multi-step demos: memory, user and conversation isolation, "
            "multi-turn RAG and routing.",
        ),
        st.Page(
            "app_pages/system.py",
            title="System",
            icon=":material/monitor_heart:",
            help="Health of the backend and gateway, and the agent card with its skills.",
        ),
    ],
    position="top",
)

ui.render_sidebar()
st.title(page.title, icon=page.icon)
page.run()
