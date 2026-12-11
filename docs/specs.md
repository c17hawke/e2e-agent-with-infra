# Specs

Current specifications and design decisions. Update this file after every spec or design change (and add a line to the change log). The picture is in `HLD.md`; risks are in `risk.md`.

## Services

| Service | Folder | Port (container) | Published | Needs |
|---|---|---|---|---|
| pgvector | `services/pgvector` | 5432 | 5433 (dev) | none |
| knowledge-mcp | `services/knowledge-mcp` | 8000 | no | pgvector, litellm (embeddings) |
| web-search-mcp | `services/web-search-mcp` | 8000 | no | Tavily |
| agent-service | `services/agent-service` | 9999 | 9999 (dev) | litellm (models + MCP), langfuse-web, both MCP servers |
| backend | `services/backend` | 8000 | 8080 (`BACKEND_PORT`) | agent-service (via litellm A2A) |
| ingest (job) | same image as knowledge-mcp | none | no | pgvector, litellm. Profile `tools`. |
| seed-prompts (job) | same image as agent-service | none | no | langfuse-web. Profile `tools`. |
| litellm | `infra/litellm` (`ghcr.io/berriai/litellm:v1.113.2`) | 4000 | 4000 (`LITELLM_PORT`) | platform-postgres (db `litellm`), redis, Groq, OpenAI |
| langfuse-web | `infra/langfuse` (`langfuse:4`) | 3000 | 3000 (`LANGFUSE_PORT`) | platform-postgres (db `langfuse`), redis, clickhouse, seaweedfs |
| langfuse-worker | `infra/langfuse` (`langfuse-worker:4`) | 3030 | no | same as langfuse-web |
| clickhouse | `infra/langfuse` (`26.3.62.3`) | 8123, 9000 | no | none |
| seaweedfs (+ `seaweedfs-init` job) | `infra/langfuse` (`4.57`) | 8333 (S3), 9333 | 8333 (`SEAWEEDFS_S3_PORT`) | none |
| platform-postgres | `infra/platform` (`postgres:17`) | 5432 | no | none |
| redis | `infra/platform` (`redis:7`, `noeviction`) | 6379 | no | none |

## Environment variables (per service)

| Service | Variables |
|---|---|
| knowledge-mcp, ingest | `DATABASE_URL` (set by compose), `LITELLM_BASE_URL`, `LITELLM_API_KEY` (from `KNOWLEDGE_LITELLM_API_KEY`, default master key) |
| web-search-mcp | `TAVILY_API_KEY` |
| agent-service, seed-prompts | `LITELLM_BASE_URL`, `LITELLM_API_KEY` (from `AGENT_LITELLM_API_KEY`), `ORCHESTRATOR_MODEL`, `WORKER_MODEL`, optional `KNOWLEDGE_MCP_URL` / `WEB_SEARCH_MCP_URL` (default `{LITELLM_BASE_URL}/mcp/<server>`), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`, `LANGFUSE_TRACING_ENVIRONMENT`, `A2A_PUBLIC_URL`, `A2A_HOST`, `A2A_PORT` |
| backend | `AGENT_SERVICE_URL` (compose: `http://litellm:4000/a2a/nimbus-assistant`), `AGENT_SERVICE_API_KEY` (from `BACKEND_LITELLM_API_KEY`), `CORS_ORIGINS`, `AGENT_TIMEOUT_SECONDS` (default 120). Compose also reads `BACKEND_PORT` |
| litellm | `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DATABASE_URL`, `GROQ_API_KEY`, `GROQ_MODEL_01` / `_02` (as `groq/<model>`), `OPENAI_API_KEY`, Redis, `LANGFUSE_PUBLIC_KEY` / `_SECRET_KEY`, `LANGFUSE_OTEL_HOST`, `LITELLM_OTEL_V2=true` |
| langfuse-web / worker | `DATABASE_URL`, `SALT`, `ENCRYPTION_KEY`, `NEXTAUTH_SECRET`, `CLICKHOUSE_*`, `REDIS_*`, `LANGFUSE_S3_{EVENT_UPLOAD,MEDIA_UPLOAD,BATCH_EXPORT}_*` (SeaweedFS, path-style), `LANGFUSE_INIT_*` (org `demo-org`/Demo-org, project `project-one`/Project-One, keys, admin user) |

Compose reads the root `.env` (provider keys, app settings) plus, per include, `infra/platform/.env`, `infra/langfuse/.env` and `infra/litellm/.env` (platform secrets; see `docs/setup.md` for which variable lives where). It passes each service only its own variables. The root `.env` wins on a name clash.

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

**LiteLLM gateway** (`http://litellm:4000`; auth `Authorization: Bearer <key>`, or `x-litellm-api-key` for MCP)
- OpenAI-compatible `/v1/chat/completions` with models `orchestrator-llm`, `worker-llm`; `/v1/embeddings` with `text-embedding-3-small`. Retries 2, timeout 60 s, fallback `worker-llm` -> `orchestrator-llm`.
- Request `metadata` (`session_id`, `trace_name`, `tags`, `trace_user_id`) is forwarded to Langfuse. agent-service sends `session_id` = A2A context id on every call of a run.
- MCP: `/mcp/knowledge_mcp`, `/mcp/web_search_mcp` (streamable HTTP). Tool names are prefixed: `knowledge_mcp-search_knowledge_base`, `web_search_mcp-web_search`; agent-service resolves the prefix.
- A2A: `/a2a/nimbus-assistant` (JSON-RPC, card at `/.well-known/agent-card.json` below it, URL rewritten to the gateway). The card declares `capabilities.streaming`, so progress events pass through; clients also accept a single final `Task`.

**Langfuse** (Project-One)
- One trace per agent run: root observation `nimbus-assistant` (type agent) with input = question, output = answer (level ERROR + status message on failure), session id = A2A context id, tags `agent-service`, `a2a` or `cli`. LangChain spans and generations nest under it.
- Prompts (text, label `production`): `orchestrator-system`, `rag-rewrite-query`, `rag-grade-document`, `rag-answer` (variable `{{context}}`), `web-agent-system`. RAG generations link to the prompt version.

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
- Embeddings via the OpenAI API (through LiteLLM), so no PyTorch in any image.
- LiteLLM is the only holder of provider keys and the single entry point for models, MCP servers and the A2A agent; services use OpenAI-compatible clients and gateway aliases.
- Langfuse v4 self-hosted, with SeaweedFS replacing MinIO; Langfuse and LiteLLM share one platform Postgres (separate databases) and one Redis (prefixed keys). pgvector stays app-only.
- Agent traces come from the agent's Langfuse callback; gateway generations are grouped with them by session rather than nested, to avoid duplicate generations.

## Change log

| Date | Change |
|---|---|
| 2026-12-11 | Platform secrets moved from the root `.env` to `infra/platform/.env`, `infra/langfuse/.env`, `infra/litellm/.env` (each with `.env.example`); our services moved from the root compose to `services/compose.yml`, so the root compose only includes. Verified end to end: all 13 containers healthy, gateway models/MCP/agent/embeddings, prompts seeded, 22 chunks ingested, KB and web answers through the backend, traces in Langfuse. |
| 2026-12-11 | Added LiteLLM gateway (models, embeddings, MCP, A2A) and self-hosted Langfuse v4 (tracing, prompt management) with platform Postgres, Redis, ClickHouse and SeaweedFS. Backend, agent-service and knowledge-mcp now call through LiteLLM; `langchain-groq` removed. Verified with an isolated stack: headless init, model/MCP/agent registration, MCP tool listing and key auth through the gateway, A2A streaming through the gateway (to a 401 from Groq with dummy keys), traces with session, prompt links and gateway generations. |
| 2026-12-11 | Orchestrator exposed over A2A in a container (single package). |
| 2026-12-11 | Embeddings moved from local sentence-transformers to OpenAI `text-embedding-3-small`; image 12.4 GB to 644 MB. |
| 2026-12-11 | Backend published on host port 8080 (8000 is often taken). Verified end to end through the backend: KB, web, both, memory, 502 when knowledge-mcp is down. |
| 2026-12-11 | Split into `services/`: pgvector, knowledge-mcp (FastMCP + ingest), web-search-mcp (FastMCP), agent-service (A2A, async MCP adapters), backend (FastAPI `/chat`, `/chat/stream`). Root compose only. |
