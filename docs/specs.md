# Specs

Current specifications and design decisions. Update this file after every spec or design change (and add a line to the change log). The picture is in `HLD.md`; risks are in `risk.md`.

## Services

| Service | Folder | Port (container) | Published | Needs |
|---|---|---|---|---|
| pgvector | `services/pgvector` | 5432 | 5433 (dev) | none. Databases `vectordb`, `memorydb` |
| memory-mcp | `services/memory-mcp` | 8000 | no | pgvector (`memorydb`), litellm (embeddings) |
| agent-redis | `services/compose.yml` (`redis:8.2`, AOF everysec, `noeviction`, volume `agent-redis-data`) | 6379 | no | none. Needs `AGENT_REDIS_PASSWORD` |
| knowledge-mcp | `services/knowledge-mcp` | 8000 | no | pgvector, litellm (embeddings) |
| web-search-mcp | `services/web-search-mcp` | 8000 | no | Tavily |
| agent-service | `services/agent-service` | 9999 | 9999 (dev) | litellm (models + MCP), langfuse-web, the three MCP servers, agent-redis |
| backend | `services/backend` | 8000 | 8080 (`BACKEND_PORT`) | agent-service (via litellm A2A) |
| demo-frontend | `services/demo-frontend` (Streamlit) | 8501 | 8501 (`FRONTEND_PORT`) | backend (chat), litellm (MCP admin and tools, agent card) |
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
| memory-mcp | `MEMORY_DATABASE_URL` (set by compose; default local `postgresql://postgres:postgres@localhost:5433/memorydb`), `MEMORY_TTL_DAYS` (0 = never), `LITELLM_BASE_URL`, `LITELLM_API_KEY` (from `MEMORY_LITELLM_API_KEY`, default master key) |
| web-search-mcp | `TAVILY_API_KEY` |
| agent-service, seed-prompts | `LITELLM_BASE_URL`, `LITELLM_API_KEY` (from `AGENT_LITELLM_API_KEY`), `ORCHESTRATOR_MODEL`, `WORKER_MODEL`, optional `KNOWLEDGE_MCP_URL` / `WEB_SEARCH_MCP_URL` (default `{LITELLM_BASE_URL}/mcp/<server>`), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`, `LANGFUSE_TRACING_ENVIRONMENT`, `A2A_PUBLIC_URL`, `A2A_HOST`, `A2A_PORT`; memory: `CHECKPOINT_BACKEND` (`memory` default, `redis` in compose), `AGENT_REDIS_URL`, `CHECKPOINT_TTL_MINUTES` (default 10080, 0 = never), `MEMORY_ENABLED` (default true), `MEMORY_MCP_URL` (default `{LITELLM_BASE_URL}/mcp/memory_mcp`), `DEFAULT_TENANT_ID` (`dev`), `DEFAULT_USER_ID` (`anonymous`) |
| backend | `AGENT_SERVICE_URL` (compose: `http://litellm:4000/a2a/nimbus-assistant`), `AGENT_SERVICE_API_KEY` (from `BACKEND_LITELLM_API_KEY`), `CORS_ORIGINS`, `AGENT_TIMEOUT_SECONDS` (default 120), `DEFAULT_TENANT_ID`, `DEFAULT_USER_ID`. Compose also reads `BACKEND_PORT` |
| demo-frontend | `BACKEND_URL` (compose: `http://backend:8000`), `LITELLM_BASE_URL`, `FRONTEND_LITELLM_API_KEY` (default master key; local runs fall back to `LITELLM_API_KEY`), `AGENT_NAME` (default `nimbus-assistant`), `FRONTEND_TIMEOUT_SECONDS` (default 150), browser links `BACKEND_PUBLIC_URL`, `LANGFUSE_URL`, `LITELLM_UI_URL`. Compose also reads `FRONTEND_PORT` |
| litellm | `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DATABASE_URL`, `GROQ_API_KEY`, `GROQ_MODEL_01` / `_02` (as `groq/<model>`), `OPENAI_API_KEY`, Redis, `LANGFUSE_PUBLIC_KEY` / `_SECRET_KEY`, `LANGFUSE_OTEL_HOST`, `LITELLM_OTEL_V2=true` |
| langfuse-web / worker | `DATABASE_URL`, `SALT`, `ENCRYPTION_KEY`, `NEXTAUTH_SECRET`, `CLICKHOUSE_*`, `REDIS_*`, `LANGFUSE_S3_{EVENT_UPLOAD,MEDIA_UPLOAD,BATCH_EXPORT}_*` (SeaweedFS, path-style), `LANGFUSE_INIT_*` (org `demo-org`/Demo-org, project `project-one`/Project-One, keys, admin user) |

Compose reads the root `.env` (provider keys, app settings) plus, per include, `infra/platform/.env`, `infra/langfuse/.env` and `infra/litellm/.env` (platform secrets; see `docs/setup.md` for which variable lives where). It passes each service only its own variables. The root `.env` wins on a name clash.

## Contracts

**Backend HTTP**
- Identity: headers `X-Tenant-Id` and `X-User-Id` on both chat endpoints, each `[A-Za-z0-9_.-]{1,64}`; invalid gives 400; missing falls back to `DEFAULT_TENANT_ID` / `DEFAULT_USER_ID`. They must be set by an upstream auth proxy that strips client-supplied copies; the backend has no auth.
- `POST /chat` body `{"message": str (1-4000 chars), "conversation_id": str?}` returns `{"answer": str, "conversation_id": str}`. Errors: 400 invalid identity header, 422 invalid input, 502 agent unavailable or failed, 504 agent timeout.
- `POST /chat/stream` same body; SSE events `status` (`{"text"}`, zero or more), `answer` (`{"text"}`), `done` (`{"conversation_id"}`), or `error` (`{"status", "detail"}`).
- `GET /health` returns `{"status": "ok"}`.
- `conversation_id` is the A2A `contextId`: same id and same user means same conversation memory.

**Demo frontend** (Streamlit, `services/demo-frontend`; a demo and admin tool, not a product UI)
- Chat goes only through the backend: `POST /chat/stream` (default) or `POST /chat`, with `X-Tenant-Id` / `X-User-Id` from the sidebar and the `conversation_id` the backend returned. Conversations are listed per identity for the browser session; the server keeps the history.
- Memory page: memory-mcp `list_memories`, `search_memories`, `save_memory`, `delete_memory` and `forget_user`, through `{LITELLM_BASE_URL}/mcp/memory_mcp` (header `x-litellm-api-key`), for the sidebar identity.
- Tools page: `search_knowledge_base` and `web_search` through `/mcp/knowledge_mcp` and `/mcp/web_search_mcp`, without an LLM.
- System page: backend `/health`, LiteLLM `/health/liveliness`, and the agent card at `/a2a/<AGENT_NAME>/.well-known/agent-card.json` (`Authorization: Bearer`).
- All pre-canned inputs (identities, prompts, memory and tool examples, scenarios) are in `demo_frontend/presets.py`.

**Agent service (A2A 1.0, JSON-RPC)**
- Agent card: `GET /.well-known/agent-card.json`. JSON-RPC endpoint: `/a2a/jsonrpc/`. Health: `GET /health`.
- Task lifecycle per request: `Task`, `WORKING` ("Thinking...", then "Calling <tool>"), an `answer` artifact, then `COMPLETED` or `FAILED`.
- Request metadata: `message.metadata = {"tenant_id", "user_id"}` (set by the backend). Missing values use the defaults; invalid ones (not `[A-Za-z0-9_.-]{1,64}`) fail the task (`FAILED`).
- LangGraph `thread_id` = `<tenant_id>:<user_id>:<contextId>`, so another user guessing a conversation id gets an empty thread. Checkpoints go to Redis (`CHECKPOINT_BACKEND=redis`, TTL refreshed on read) or an in-process `InMemorySaver`. The orchestrator gets `AgentContext(tenant_id, user_id)` as runtime context; the Langfuse trace gets `user_id` = user and tag `tenant:<tenant>`.
- Context size: `SummarizationMiddleware` (trigger 6000 tokens, keep the last 20 messages; summary model = `worker-llm`).
- Long-term memory in the orchestrator: before each turn `MemoryRecallMiddleware` searches the top 5 memories for the user's message (5 s timeout; any failure means none) and appends them, with the `orchestrator-memory` prompt, to the system prompt. Tools `remember(content, kind)` and `recall(query)` take tenant and user from runtime context only. `MEMORY_ENABLED=false`, user `anonymous` and `make_graph()` (LangGraph dev) have no long-term memory.

**LiteLLM gateway** (`http://litellm:4000`; auth `Authorization: Bearer <key>`, or `x-litellm-api-key` for MCP)
- OpenAI-compatible `/v1/chat/completions` with models `orchestrator-llm`, `worker-llm`; `/v1/embeddings` with `text-embedding-3-small`. Retries 2, timeout 60 s, fallback `worker-llm` -> `orchestrator-llm`.
- Request `metadata` (`session_id`, `trace_name`, `tags`, `trace_user_id`) is forwarded to Langfuse. agent-service sends `session_id` = A2A context id on every call of a run.
- MCP: `/mcp/knowledge_mcp`, `/mcp/web_search_mcp`, `/mcp/memory_mcp` (streamable HTTP). Tool names are prefixed: `knowledge_mcp-search_knowledge_base`, `web_search_mcp-web_search`, `memory_mcp-save_memory`, ...; agent-service resolves the prefix.
- A2A: `/a2a/nimbus-assistant` (JSON-RPC, card at `/.well-known/agent-card.json` below it, URL rewritten to the gateway). The card declares `capabilities.streaming`, so progress events pass through; clients also accept a single final `Task`.

**Langfuse** (Project-One)
- One trace per agent run: root observation `nimbus-assistant` (type agent) with input = question, output = answer (level ERROR + status message on failure), session id = A2A context id, tags `agent-service`, `a2a` or `cli`. LangChain spans and generations nest under it.
- Prompts (text, label `production`): `orchestrator-system`, `rag-rewrite-query`, `rag-grade-document`, `rag-answer` (variable `{{context}}`), `web-agent-system`, `orchestrator-memory` (guidance on using memories). RAG generations link to the prompt version.

**MCP tools** (streamable HTTP at `/mcp`)
- knowledge-mcp: `search_knowledge_base(query: str, k: int = 4)` returns `[{content, source}]`, k clamped to 1-10.
- memory-mcp: `tenant_id` and `user_id` are the first two arguments of every tool, supplied by the calling service and validated against `[A-Za-z0-9_.-]{1,64}`. `save_memory(tenant_id, user_id, content, kind="fact")` (idempotent: id is a uuid5 of the normalized content), `search_memories(..., query, k=5)` (k 1-20), `list_memories(..., limit=20)` (newest first, 1-100), `delete_memory(..., memory_id)`, `forget_user(...)`. Namespace `("tenant", tenant_id, "user", user_id, "memories")`. The server trusts these arguments from any caller that can reach it, so restrict access with LiteLLM keys.
- web-search-mcp: `web_search(query: str, max_results: int = 5)` returns `[{title, url, content}]`, clamped to 1-10.

**Data**
- pgvector collection `nimbus_docs`, 1536-dim vectors (`text-embedding-3-small`), chunks 800/100 after a markdown header split, ids `<file>::<n>`.
- Long-term memory: database `memorydb` on the pgvector Postgres (created by `initdb/02-memorydb.sql` on fresh volumes, and by memory-mcp at startup if missing), LangGraph `AsyncPostgresStore` with a semantic index on field `content` (`text-embedding-3-small`, 1536 dims). Optional `MEMORY_TTL_DAYS` (0 = never) with a TTL sweeper; reads renew it.
- Conversation checkpoints: `agent-redis`, keys managed by `AsyncRedisSaver`, TTL `CHECKPOINT_TTL_MINUTES`.

## Decisions

- Folder-per-service under `services/`, one `pyproject.toml`/`uv.lock` each, root compose only.
- A2A between backend and agent: open standard and streaming; a plain REST wrapper would be simpler for one private caller (see `reference.md`).
- Knowledge and web search sit behind narrow MCP tools (no raw SQL), so the agent holds no DB, OpenAI or Tavily credentials.
- Ingest is a run-once container, not Airflow (Airflow needs 4 GB+ Docker memory and several containers).
- Embeddings via the OpenAI API (through LiteLLM), so no PyTorch in any image.
- LiteLLM is the only holder of provider keys and the single entry point for models, MCP servers and the A2A agent; services use OpenAI-compatible clients and gateway aliases.
- Langfuse v4 self-hosted, with SeaweedFS replacing MinIO; Langfuse and LiteLLM share one platform Postgres (separate databases) and one Redis (prefixed keys). pgvector stays app-only.
- Agent traces come from the agent's Langfuse callback; gateway generations are grouped with them by session rather than nested, to avoid duplicate generations.

- Short-term memory in Redis 8 (native TTL and JSON/search modules that `langgraph-checkpoint-redis` needs), in its own container so Langfuse/LiteLLM Redis 7 is untouched.
- Long-term memory is its own MCP service, so the backend (Postgres/pgvector today, chosen as durable and already deployed) can be swapped, for example for Mem0, without touching the agent. Rejected: Redis Iris (managed/commercial, Redis Cloud or self-managed Kubernetes only) and open-source `redis/agent-memory-server` (deprecated per its README; cannot confirm its LLM calls go through LiteLLM).
- Identity is infrastructure-supplied (headers, then A2A metadata, then runtime context), never a model argument.
- LLM response caching (LiteLLM `cache_params`) is a separate future concern.
- The demo frontend is Streamlit (Python, no build step, native chat and status elements). It chats only through the backend; memory admin and raw tool calls go to the MCP servers through the gateway with its own key, because the backend has no admin API and must not grow one for a demo.

## Change log

| Date | Change |
|---|---|
| 2026-12-11 | New `demo-frontend` (Streamlit, :8501): Chat (stream or blocking, identities, conversations), Memory (memory-mcp admin), Tools (raw MCP), Scenarios (scripted isolation and memory demos), System (health, agent card), with pre-canned inputs on every page. New `FRONTEND_LITELLM_API_KEY` and `FRONTEND_PORT`. Image built and healthy; System page checked against the running stack. |
| 2026-12-11 | Memory and multi-tenancy: conversation checkpoints in `agent-redis` (TTL, summarization of long threads); new `memory-mcp` (LangGraph store on pgvector `memorydb`) registered in LiteLLM; orchestrator recalls and saves per-user memories (`orchestrator-memory` prompt); backend reads `X-Tenant-Id` / `X-User-Id` and sends them as A2A metadata; `thread_id` is `<tenant>:<user>:<contextId>`. Not yet verified end to end through the LiteLLM A2A gateway (metadata forwarding). |
| 2026-12-11 | Platform secrets moved from the root `.env` to `infra/platform/.env`, `infra/langfuse/.env`, `infra/litellm/.env` (each with `.env.example`); our services moved from the root compose to `services/compose.yml`, so the root compose only includes. Verified end to end: all 13 containers healthy, gateway models/MCP/agent/embeddings, prompts seeded, 22 chunks ingested, KB and web answers through the backend, traces in Langfuse. |
| 2026-12-11 | Added LiteLLM gateway (models, embeddings, MCP, A2A) and self-hosted Langfuse v4 (tracing, prompt management) with platform Postgres, Redis, ClickHouse and SeaweedFS. Backend, agent-service and knowledge-mcp now call through LiteLLM; `langchain-groq` removed. Verified with an isolated stack: headless init, model/MCP/agent registration, MCP tool listing and key auth through the gateway, A2A streaming through the gateway (to a 401 from Groq with dummy keys), traces with session, prompt links and gateway generations. |
| 2026-12-11 | Orchestrator exposed over A2A in a container (single package). |
| 2026-12-11 | Embeddings moved from local sentence-transformers to OpenAI `text-embedding-3-small`; image 12.4 GB to 644 MB. |
| 2026-12-11 | Backend published on host port 8080 (8000 is often taken). Verified end to end through the backend: KB, web, both, memory, 502 when knowledge-mcp is down. |
| 2026-12-11 | Split into `services/`: pgvector, knowledge-mcp (FastMCP + ingest), web-search-mcp (FastMCP), agent-service (A2A, async MCP adapters), backend (FastAPI `/chat`, `/chat/stream`). Root compose only. |
