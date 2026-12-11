"""Call the MCP tools the sub-agents use, directly through the gateway (no LLM involved)."""

import streamlit as st

from demo_frontend import ui
from demo_frontend.gateway import GatewayError
from demo_frontend.presets import KNOWLEDGE_QUERIES, WEB_QUERIES

gateway = ui.get_clients().gateway

st.caption(
    "These are the raw tools behind the agents: what the RAG agent retrieves and what the "
    "web agent sees, before any model rewrites, grades or summarises it."
)

tool = st.segmented_control(
    "Tool",
    ["Knowledge base", "Web search"],
    default="Knowledge base",
    key="tool_choice",
    label_visibility="collapsed",
)

if tool == "Knowledge base":
    st.markdown("`knowledge_mcp` · `search_knowledge_base(query, k)` over pgvector")
    ui.preset_pills("Example queries", KNOWLEDGE_QUERIES, target_key="kb_query", key="kb_preset")
    with st.form("kb_form"):
        query = st.text_input("Query", key="kb_query", placeholder="What do the docs say about …")
        k = st.slider("Chunks (k)", 1, 10, 4, key="kb_k")
        submitted = st.form_submit_button("Search", icon=":material/search:")
    if submitted and query.strip():
        try:
            chunks = gateway.search_knowledge_base(query.strip(), k)
        except GatewayError as exc:
            st.error(str(exc), title="Knowledge search failed", icon=":material/error:")
        else:
            if not chunks:
                st.caption("No chunks. Has `docker compose run --rm ingest` been run?")
            for i, chunk in enumerate(chunks, 1):
                with st.container(border=True):
                    st.badge(
                        f"{i} · {chunk.get('source', 'unknown')}", icon=":material/description:"
                    )
                    st.markdown(chunk.get("content", ""))

elif tool == "Web search":
    st.markdown("`web_search_mcp` · `web_search(query, max_results)` over Tavily")
    ui.preset_pills("Example queries", WEB_QUERIES, target_key="web_query", key="web_preset")
    with st.form("web_form"):
        query = st.text_input("Query", key="web_query", placeholder="Search the public web")
        max_results = st.slider("Results", 1, 10, 5, key="web_max")
        submitted = st.form_submit_button("Search", icon=":material/travel_explore:")
    if submitted and query.strip():
        try:
            results = gateway.web_search(query.strip(), max_results)
        except GatewayError as exc:
            st.error(str(exc), title="Web search failed", icon=":material/error:")
        else:
            if not results:
                st.caption("No results.")
            for result in results:
                with st.container(border=True):
                    st.markdown(f"**[{result.get('title', 'Untitled')}]({result.get('url', '')})**")
                    st.caption(result.get("url", ""))
                    st.markdown(result.get("content", ""))
