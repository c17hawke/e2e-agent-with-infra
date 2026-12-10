# Specs

Current specifications and design decisions. Update this file after every spec or design change (and add a line to the change log). The picture is in `HLD.md`; risks are in `risk.md`.

## Services

| Service | Folder | Port (container) | Published | Needs |
|---|---|---|---|---|
| pgvector | `services/pgvector` | 5432 | 5433 (dev) | none |
| knowledge-mcp | `services/knowledge-mcp` | 8000 | no | pgvector, OpenAI |
| web-search-mcp | `services/web-search-mcp` | 8000 | no | Tavily |
| agent-service | `services/agent-service` | 9999 | 9999 (dev) | both MCP servers, Groq |
| backend | `services/backend` | 8000 | 8080 (`BACKEND_PORT`) | agent-service |
| ingest (job) | same image as knowledge-mcp | none | no | pgvector, OpenAI. Profile `tools`. |

## Environment variables (per service)

| Service | Variables |
|---|---|
| knowledge-mcp, ingest | `DATABASE_URL` (set by compose), `OPENAI_API_KEY` |
| web-search-mcp | `TAVILY_API_KEY` |
| agent-service | `GROQ_API_KEY`, `GROQ_MODEL_01`, `GROQ_MODEL_02`, `KNOWLEDGE_MCP_URL`, `WEB_SEARCH_MCP_URL`, `A2A_PUBLIC_URL`, `A2A_HOST`, `A2A_PORT` |
| backend | `AGENT_SERVICE_URL`, `CORS_ORIGINS`, `AGENT_TIMEOUT_SECONDS` (default 120). Compose also reads `BACKEND_PORT` (host port, default 8080) |

Compose reads the root `.env` and passes each service only its own variables.

## Contracts

**Backend HTTP**
- `POST /chat` body `{"message": str (1-4000 chars), "conversation_id": str?}` returns `{"answer": str, "conversation_id": str}`. Errors: 422 invalid input, 502 agent unavailable or failed, 504 agent timeout.
- `POST /chat/stream` same body; SSE events `status` (`{"text"}`, zero or more), `answer` (`{"text"}`), `done` (`{"conversation_id"}`), or `error` (`{"status", "detail"}`).
- `GET /health` returns `{"status": "ok"}`.
- `conversation_id` is the A2A `contextId`: same id means same memory.

**Agent service (A2A 1.0, JSON-RPC)**
- Agent card: `GET /.well-known/agent-card.json`. JSON-RPC endpoint: `/a2a/jsonrpc/`. Health: `GET /health`.
- Task lifecycle per request: `Task`, `WORKING` ("Thinking...", then "Calling <tool>"), an `answer` artifact, then `COMPLETED` or `FAILED`.
- `contextId` becomes the LangGraph `thread_id` (in-memory checkpointer).

**MCP tools** (streamable HTTP at `/mcp`)
- knowledge-mcp: `search_knowledge_base(query: str, k: int = 4)` returns `[{content, source}]`, k clamped to 1-10.
- web-search-mcp: `web_search(query: str, max_results: int = 5)` returns `[{title, url, content}]`, clamped to 1-10.

**Data**
- pgvector collection `nimbus_docs`, 1536-dim vectors (`text-embedding-3-small`), chunks 800/100 after a markdown header split, ids `<file>::<n>`.

## Decisions

- Folder-per-service under `services/`, one `pyproject.toml`/`uv.lock` each, root compose only.
- A2A between backend and agent: open standard and streaming; a plain REST wrapper would be simpler for one private caller (see `reference.md`).
- Knowledge and web search sit behind narrow MCP tools (no raw SQL), so the agent holds no DB, OpenAI or Tavily credentials.
- Ingest is a run-once container, not Airflow (Airflow needs 4 GB+ Docker memory and several containers).
- Embeddings via the OpenAI API, so no PyTorch in any image.

## Change log

| Date | Change |
|---|---|
| 2026-12-11 | Orchestrator exposed over A2A in a container (single package). |
| 2026-12-11 | Embeddings moved from local sentence-transformers to OpenAI `text-embedding-3-small`; image 12.4 GB to 644 MB. |
| 2026-12-11 | Backend published on host port 8080 (8000 is often taken). Verified end to end through the backend: KB, web, both, memory, 502 when knowledge-mcp is down. |
| 2026-12-11 | Split into `services/`: pgvector, knowledge-mcp (FastMCP + ingest), web-search-mcp (FastMCP), agent-service (A2A, async MCP adapters), backend (FastAPI `/chat`, `/chat/stream`). Root compose only. |
