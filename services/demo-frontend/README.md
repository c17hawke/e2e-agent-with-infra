# demo-frontend

A Streamlit demo UI for the whole system, with pre-canned inputs on every page. It doesn't import any other service.

- Pages:
  - **Chat** (backend `POST /chat/stream` or `POST /chat`, with the identity as `X-Tenant-Id` / `X-User-Id` headers); each answer shows an AI-generated label with its provenance id and an Export menu (Markdown, PDF, DOCX via backend `POST /export`)
  - **Memory** (memory-mcp list / search / save / delete / forget)
  - **Tools** (knowledge-mcp and web-search-mcp, called raw)
  - **Scenarios** (scripted multi-step demos)
  - **System** (health and the agent card)
- The Memory and Tools pages and the agent card go through the LiteLLM gateway (`/mcp/<server>`, `/a2a/<agent>`) and need a gateway key.
- Port: 8501.
- Environment variables:
  - `BACKEND_URL` (default `http://localhost:8080`)
  - `LITELLM_BASE_URL` (default `http://localhost:4000`)
  - `FRONTEND_LITELLM_API_KEY` (falls back to `LITELLM_API_KEY`)
  - `AGENT_NAME` (default `nimbus-assistant`)
  - `FRONTEND_TIMEOUT_SECONDS` (default 150)
  - Browser links: `BACKEND_PUBLIC_URL`, `LANGFUSE_URL`, `LITELLM_UI_URL`
- Pre-canned content lives in `src/demo_frontend/presets.py`. The knowledge-base questions match `services/knowledge-mcp/data/`.
- Run from source: `uv sync && uv run demo-frontend` (extra arguments go to Streamlit, e.g. `--server.port 8600`).
- Tests: `uv run pytest` (offline: fake clients, in-process FastMCP servers, Streamlit `AppTest`).
