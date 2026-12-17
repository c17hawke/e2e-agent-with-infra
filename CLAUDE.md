# CLAUDE.md

A multi-service agent system. A Streamlit **demo-frontend** (or any client, through the JWT **auth-proxy**) chats through a FastAPI **backend**, which calls an **agent-service** over A2A. The agent service runs an orchestrator (LangChain `create_agent`) that routes questions to a RAG agent (LangGraph `StateGraph`) and a web-search agent (`create_agent`). Both get their data through MCP servers: **knowledge-mcp** (FastMCP over pgvector) and **web-search-mcp** (FastMCP over Tavily). The orchestrator also has per-user long-term memory through **memory-mcp** (FastMCP over a LangGraph store on pgvector), and keeps conversations in its own Redis (`agent-redis`). Each service lives in its own folder under `services/`.

Platform (third-party, under `infra/`, pulled in by the root compose with `include:`; our services are included from `services/compose.yml`, each include reading only the `.env` files it needs):
- **LiteLLM** (`infra/litellm`) is the AI gateway for all traffic:
  - chat models as aliases `orchestrator-llm` / `worker-llm` (Groq upstream)
  - embeddings `text-embedding-3-small` (OpenAI upstream)
  - the MCP servers at `/mcp/<server>`
  - the agent at `/a2a/nimbus-assistant`
  - guardrails (`guardrails:`, 11 `default_on`: built-in content filter, Presidio, OpenAI moderation, custom guardrails in `infra/litellm/custom_guardrails`): input PII/secrets, high-risk PII (Presidio), prompt injection, invisible Unicode, MCP tool arguments (`pre_mcp_call`) and results, model output (moderation, canary leak); names/locations are masked in logs only. Per-service virtual keys come from `infra/litellm/key_policies.json` via `mint_keys.py`; `check_keys.py` probes their access on the running gateway.
- **Langfuse v4** (`infra/langfuse`, org *Demo-org*, project *Project-One*) does tracing and prompt management. It stores data in `platform-postgres`, `redis`, ClickHouse and SeaweedFS (S3).

## Hard rules

- **Never read, open, print, cat, grep or edit any `.env`** (the root one and `infra/*/.env`). To learn which variables exist, read the `.env.example` beside it. If you add a new variable, add it to the right `.env.example` with a placeholder and tell the user to set it in that `.env` themselves. Root `.env`: provider keys and app settings; `infra/platform`, `infra/langfuse`, `infra/litellm` `.env`: each folder's own secrets.
- **Use uv only.** Use `uv add` / `uv remove` / `uv sync` / `uv run`. Never use `pip`, and never edit dependency lists in a `pyproject.toml` by hand.
- **One project per service.** Each folder under `services/` has its own `pyproject.toml`, `uv.lock`, `Dockerfile` and tests. Run uv from inside the service folder (or `uv run --project services/<name> ...`). Services talk only over the network (A2A, MCP, SQL), never by importing each other.
- The **backend must not import LangGraph or LangChain**; it only speaks A2A to the agent service.
- Use the current LangGraph / LangChain 1.x APIs:
  - `langchain.agents.create_agent`, not the deprecated `langgraph.prebuilt.create_react_agent`
  - `langgraph.checkpoint.memory.InMemorySaver`
  - `langchain_postgres.PGVector`
- Treat `message.text` as a property, not a method.
- **Every LLM, embedding, MCP and A2A call goes through LiteLLM.** Services use OpenAI-compatible clients (`langchain-openai`) pointed at `LITELLM_BASE_URL` with a LiteLLM key, and only gateway aliases as model names. Never add a provider SDK (`langchain-groq`, ...) or provider key to a service; add the model to `infra/litellm/config.yaml` instead.
- **Langfuse is optional at runtime and in tests.** Tracing and prompts degrade to no-ops / built-in defaults when its keys are unset, and must never fail a request. New prompts go in `agent_service/prompts.py` (`DEFAULT_PROMPTS`, used as the Langfuse fallback) and are created by `seed-prompts`.
- **Keep the docs in step.** After a spec or design change, update `docs/specs.md` in the same task, and `docs/risk.md` if a risk changed. After a major infra, architecture or flow change, use the `update-hld` skill (`.claude/skills/update-hld`). `docs/setup.md` must follow setup steps, env vars and infra. In `ROADMAP.md`, tick an item (`- [x]`) when it is done, and add new planned work as unchecked items. `docs/specs.md` is the rebuild spec: keep its service internals and Mermaid diagrams in line with the code.

## Commands

The full setup guide is in `docs/setup.md`.

```bash
docker compose up -d --build            # app services + LiteLLM (:4000) + Langfuse (:3000) and their stores
docker compose --profile tools build    # rebuild ingest / seed-prompts (up --build skips the tools profile)
docker compose run --rm seed-prompts    # create missing agent prompts in Langfuse (label "production")
docker compose run --rm ingest          # (re)load knowledge-mcp/data/*.md into pgvector "nimbus_docs"
docker compose -f docker-compose.yml -f compose.prod.yml up -d   # production overlay (no dev ports, keys + secrets required)
curl -X POST localhost:8080/chat -H 'content-type: application/json' -d '{"message":"Who is the CTO?"}'

# per service (run inside services/<name>, or add --project services/<name>)
uv sync
uv run pytest                           # offline tests: fakes, no keys / DB / network
uv run ruff check . && uv run ruff format .   # shared config: ruff.toml at the repo root
uv run chat ["question"]                # agent-service: orchestrator REPL (needs LiteLLM reachable)
uv run backend-client "question"        # backend: ask the agent service over A2A
uv run mint-token --tenant t --user u   # auth-proxy: dev HS256 token (needs AUTH_JWT_SECRET)
uv run demo-frontend                    # demo-frontend: Streamlit UI on :8501 (also in compose)
uv run provenance-keygen                # agent-service: Ed25519 key pair for PROVENANCE_SIGNING_KEY / PROVENANCE_PUBLIC_KEY
uv run --project infra/litellm/custom_guardrails pytest   # custom LiteLLM guardrail tests

# local code quality (optional; own compose project, not in the root compose)
docker compose -f infra/sonarqube/compose.yml up -d --wait   # SonarQube :9000 + its Postgres
bash scripts/sonar-scan.sh [service ...]                     # pytest --cov + ruff JSON + scanner
```

## Architecture

| Service | Role |
|---|---|
| `infra/platform` | `platform-postgres` (databases `langfuse`, `litellm`; created by `initdb/`) and `redis` (Langfuse queues, LiteLLM router state). |
| `infra/langfuse` | `langfuse-web` (:3000, headless init of org/project/keys/user from `LANGFUSE_INIT_*`), `langfuse-worker`, `clickhouse`, `seaweedfs` (S3 on :8333) + one-shot `seaweedfs-init` (bucket). |
| `infra/litellm` | `litellm` (:4000) and `config.yaml`: `model_list` aliases, `router_settings` (retries, fallbacks, Redis), `callbacks: ["langfuse_otel"]`, `mcp_servers`, `agents`. `custom_guardrails/` is its own uv project (package `nimbus_guardrails`, `litellm[proxy]` pinned to the image version; mounted read-only at `/app/nimbus_guardrails`, referenced as `nimbus_guardrails.<module>.<Class>`) with `invisible-unicode` and `canary-leak`. |
| `infra/presidio` | `presidio-analyzer` + `presidio-anonymizer` (pinned `PRESIDIO_IMAGE_TAG`, included from the root compose, env from `infra/litellm/.env`), used by the LiteLLM guardrails `input-pii-highrisk` (block) and `pii-ner-logs` (logging only). |
| `infra/sonarqube` | Optional, local only (no CI). Its own compose project (`-f infra/sonarqube/compose.yml`, reads only `infra/sonarqube/.env`): `sonarqube` Community Build (:9000, pinned `SONARQUBE_IMAGE_TAG`), `sonar-postgres`, `sonar-scanner` (profile `scan`). One project per service from `services/*/sonar-project.properties` (`nimbus-<service>`); `scripts/sonar-scan.sh` runs tests with coverage and Ruff (JSON, paths made relative) and then the scanner. |
| `services/pgvector` | `pgvector/pgvector:pg17` image plus init scripts that create the `vector` extension and the `memorydb` database. Host port 5433. |
| `services/knowledge-mcp` | FastMCP server (`/mcp`, `/health`) with the tool `search_knowledge_base(query, k)`. Owns `data/*.md`, embeddings and pgvector access. `ingest.py` splits markdown (headers, then 800/100) and loads it with deterministic ids. `uv run ingest` / `docker compose run --rm ingest`. |
| `services/memory-mcp` | FastMCP server (`/mcp`, `/health`) with the tools `save_memory`, `search_memories`, `list_memories`, `delete_memory`, `forget_user`; `tenant_id` and `user_id` are the first arguments, namespace `("tenant", t, "user", u, "memories")`. LangGraph `AsyncPostgresStore` with a pgvector index in database `memorydb` (embeddings via LiteLLM). Optional `MEMORY_TTL_DAYS`. `uv run memory-mcp`. |
| `agent-redis` (in `services/compose.yml`) | Redis 8 (`AGENT_REDIS_PASSWORD`, AOF, `noeviction`, no host port) holding LangGraph checkpoints with a TTL. Separate from the platform `redis`. |
| `services/web-search-mcp` | FastMCP server (`/mcp`, `/health`) with the tool `web_search(query, max_results)` over Tavily. Owns `TAVILY_API_KEY`. |
| `services/agent-service` | `a2a/server.py` serves the orchestrator over A2A JSON-RPC (agent card at `/.well-known/agent-card.json`); `a2a/executor.py` builds an `AgentContext` (`context.py`) from the A2A message metadata (`tenant_id`, `user_id`) and maps `context_id` to the LangGraph `thread_id` `<tenant>:<user>:<context_id>`. `checkpointer.py` opens the checkpointer (`CHECKPOINT_BACKEND` `memory` or `redis`); `memory.py` has the long-term memory client, recall middleware and `remember` / `recall` tools. `agents/` holds the orchestrator (`build_orchestrator`, `make_graph` for `langgraph.json`), the RAG graph (`build_rag_graph`: rewrite_query, retrieve, grade_documents, generate or not_found) and the web agent (`build_web_agent`). `mcp_tools.py` adapts the MCP servers via the gateway (`McpRetriever`, `build_web_search_tool`; resolves gateway-prefixed tool names such as `knowledge_mcp-search_knowledge_base`; a guardrail-blocked result is withheld, not fatal). `guardrails.py`: `guardrail_block_reason()` spots the gateway's `Content blocked:` errors; the executor then rolls back the turn and ends the task `REJECTED` with the generic `REFUSAL` (the reason goes only to logs and Langfuse). `llm.py`: `get_chat_model("orchestrator" \| "worker")` returns a `GatewayChatModel` (`ChatOpenAI` that adds the run's Langfuse session metadata to each request); `message_text()` strips `<think>` blocks. `tracing.py`: `trace_run()` makes one Langfuse trace per run (root `nimbus-assistant` observation with input/output, session = A2A context id) and the LangChain `CallbackHandler`. `prompts.py`: `PromptProvider` (Langfuse, label `production`, 60 s cache) / `StaticPromptProvider`, `system_prompt_middleware` for `create_agent`, `with_prompt` links generations to prompt versions. `seed_prompts.py`: `uv run seed-prompts`. `provenance.py`: Ed25519 signer (`PROVENANCE_SIGNING_KEY`, `PROVENANCE_KEY_ID`, unsigned fallback, `uv run provenance-keygen`); the executor attaches `{"ai_generated": true, "provenance": record}` to the answer artifact metadata. `guardrails.py` `BLOCK_MARKERS` also cover Presidio (`Blocked entity detected`) and moderation (`Violated OpenAI moderation policy`) blocks. `PROMPT_CANARY` is appended to every system prompt (the gateway's `canary-leak` blocks output containing it). |
| `services/demo-frontend` | Streamlit demo UI (:8501), entry `streamlit_app.py` with `st.navigation` over `app_pages/` (chat, memory, tools, scenarios, system). Chat goes only through the backend (`backend_client.py`, SSE parsing, identity headers); the memory admin, raw MCP tools and agent card go through the LiteLLM gateway (`gateway.py`, `FRONTEND_LITELLM_API_KEY`). Every pre-canned input is in `presets.py` (KB questions match `knowledge-mcp/data`). `ui.get_clients()` reads fakes from `st.session_state["clients"]` in tests (`AppTest`). The chat shows an AI-generated badge with the provenance id and an Export popover (MD/PDF/DOCX). |
| `services/auth-proxy` | FastAPI + httpx + PyJWT, the public chat entry in prod (dev :8090, prod on `BACKEND_PORT`). `auth.TokenVerifier` checks `Authorization: Bearer <JWT>`: JWKS from `AUTH_JWKS_URL` (asymmetric only), or HS256 with `AUTH_JWT_SECRET`. `exp` is required; `aud` / `iss` are checked if set. Tenant and user come from `AUTH_TENANT_CLAIM` / `AUTH_USER_CLAIM`. `main.create_app(settings, transport, verifier)` forwards only `POST /chat` and `/chat/stream` to `UPSTREAM_URL`. It drops client `X-Tenant-Id` / `X-User-Id` / `X-Proxy-Secret` / `Authorization`, sets them from the claims plus `TRUSTED_PROXY_SECRET`, and streams the response back unchanged. Errors: 401 generic (reason only in logs), 503 when no verifier is set, 502/504 when the backend is down or slow. `uv run mint-token` makes dev tokens. It forwards `POST /export` too. |
| `services/backend` | FastAPI: `POST /chat`, `POST /chat/stream` (SSE), `GET /health`. `identity.py` reads the trusted `X-Tenant-Id` / `X-User-Id` headers. With `TRUSTED_PROXY_SECRET` set it requires a matching `X-Proxy-Secret` (`hmac.compare_digest`), otherwise 401, and `agent_client.py` sends them as A2A metadata; it is the only code that talks to the agent service (in compose via the LiteLLM A2A gateway, with `AGENT_SERVICE_API_KEY`; handles streamed events and a single final `Task`). A `REJECTED` task (guardrail block) raises `AgentRejectedError` and becomes 422 `{"detail", "code": "policy_blocked"}`, also as an SSE `error` event. `ChatResponse` carries `ai_generated` + `provenance` (header `X-AI-Generated`, also on the SSE answer). `POST /export` (md/pdf/docx; `exporter.py`) verifies the provenance with `PROVENANCE_PUBLIC_KEY` (`provenance.py`; tamper gives 400 `provenance_invalid`) and embeds metadata plus a visible AI disclosure footer. |

## Conventions

- Every builder accepts injected `model` / `retriever` / `tools` / `prompts` / sub-graphs / clients. Tests use this with `FakeMessagesListChatModel` (sub-classed with a no-op `bind_tools` for `create_agent`), a fake retriever with `ainvoke`, in-process FastMCP servers, a fake `AgentClient`, and fake Langfuse clients. `tests/conftest.py` in agent-service disables Langfuse for every test, so tests never reach it even when `.env` has its keys. Keep new code injectable the same way.
- Tenant and user identity comes from the request context (`ToolRuntime.context`), never from model-chosen tool arguments. Anything that stores per-user data must be keyed by it. At the edge, only the auth proxy may set the identity headers. New public entry points must go through it, or check `X-Proxy-Secret` the way `backend/identity.py` does.
- Custom guardrails block with `fastapi.HTTPException(400, detail={"error": "Content blocked: ..."})`, never a bare `Exception` (that gives 500 and client retries). A new gateway block message format must be added to agent-service `BLOCK_MARKERS`. The `litellm` version in `infra/litellm/custom_guardrails` must match `LITELLM_IMAGE_TAG`.
- Provenance is attached at the agent boundary and must never fail a request (unsigned fallback). The Struct metadata turns `version` into a float: verifiers normalise it.
- Production differences go in `compose.prod.yml` (`!reset` ports, `${VAR:?}` for required secrets and keys), not in `services/compose.yml`, so dev keeps working without them.
- Never show users why a guardrail blocked a request: return the generic refusal and keep the reason in logs and Langfuse. New code that calls the gateway must treat a `guardrail_block_reason()` match as a policy block, not a failure.
- The RAG graph and the sub-agent tools are async because MCP calls are async: use `ainvoke` / `astream`.
- If you change `EMBEDDING_MODEL` (in `knowledge_mcp/config.py`), re-run ingest: stored vectors from another model can't be compared with new ones (and `text-embedding-3-small` vectors have 1536 dimensions).
- Network clients (LiteLLM, Langfuse, Postgres, Tavily) are created only when a builder runs with no injected dependency, so importing modules stays side-effect free apart from `load_dotenv`.
- Each service loads the repo-root `.env` for local runs (never overriding real environment variables). In compose, each service receives only the variables it needs (see `docker-compose.yml` for which `.env` files each include reads).
- The knowledge-base content in `services/knowledge-mcp/data/` is fictional. After you change it, re-run ingest.
- Ruff settings: `ruff.toml` at the repo root (line length 100, rules E, F, I, UP, B; `src = ["services/*/src"]` so each service's package sorts as first-party).
- Platform images are pinned (`LANGFUSE_IMAGE_TAG`, `LITELLM_IMAGE_TAG`, `SEAWEEDFS_IMAGE_TAG`, `SONARQUBE_IMAGE_TAG`, `SONAR_SCANNER_IMAGE_TAG`, ClickHouse in its compose file).
- A new Python service needs a `sonar-project.properties` (copy one from another service), `uv add --dev pytest-cov` and `[tool.coverage.run] source = ["src"]`, `relative_files = true` in its `pyproject.toml`, so the SonarQube scan picks it up with working coverage. LiteLLM's config schema for `mcp_servers` / `agents` changes between versions: re-check `config.yaml` when bumping it.
