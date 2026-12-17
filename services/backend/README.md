# backend

FastAPI chat API in front of the agent service. It speaks A2A and never imports LangGraph.

- `POST /chat`, `POST /chat/stream` (SSE), `POST /export` (Markdown / PDF / DOCX, labelled AI-generated, provenance checked against `PROVENANCE_PUBLIC_KEY`), `GET /health`, port 8000. Chat answers carry `ai_generated` and the agent's `provenance` record, and responses carry `X-AI-Generated: true`. See `docs/specs.md` for the contract.
- Env: `AGENT_SERVICE_URL` (in compose: the LiteLLM A2A gateway `http://litellm:4000/a2a/nimbus-assistant`), `AGENT_SERVICE_API_KEY` (LiteLLM key; unset when calling agent-service directly), `CORS_ORIGINS`, `AGENT_TIMEOUT_SECONDS`, `DEFAULT_TENANT_ID` (default `dev`), `DEFAULT_USER_ID` (default `anonymous`; used when the `X-Tenant-Id` / `X-User-Id` headers are missing).
- Run from source: `uv sync && uv run backend`. Try the agent: `uv run backend-client [--url ... --api-key ...] "question"`. Tests: `uv run pytest`.
