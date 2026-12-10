# backend

FastAPI chat API in front of the agent service. It speaks A2A and never imports LangGraph.

- `POST /chat`, `POST /chat/stream` (SSE), `GET /health`, port 8000. See `docs/specs.md` for the contract.
- Env: `AGENT_SERVICE_URL`, `CORS_ORIGINS`, `AGENT_TIMEOUT_SECONDS`.
- Run from source: `uv sync && uv run backend`. Try the agent directly: `uv run backend-client "question"`. Tests: `uv run pytest`.
