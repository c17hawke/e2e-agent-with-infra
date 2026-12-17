# Setup

How to run the whole system on your machine:
- the app: backend, agent service, two MCP servers and pgvector
- the platform: the **LiteLLM** AI gateway and self-hosted **Langfuse**, on Postgres, Redis, ClickHouse and SeaweedFS

For the design see [HLD.md](HLD.md); for contracts see [specs.md](specs.md).

## Prerequisites

| Tool | Version used | Check with |
|---|---|---|
| Docker Desktop / Docker Engine with Compose | Compose 2.20+ (for `include:`) | `docker compose version` |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | 0.9+ (only to run tests or services outside Docker) | `uv --version` |
| Python | 3.13 (uv installs it if missing) | `uv python list` |
| openssl | any (to generate secrets) | `openssl version` |

**Resources:** the full stack runs 15 containers. Give Docker Desktop at least **6 GB of RAM**: ClickHouse, Langfuse and LiteLLM use most of it.

API keys:

- **Groq** (https://console.groq.com/keys): all chat models. The free tier works but is rate-limited.
- **Tavily** (https://app.tavily.com): web search. The free tier is enough.
- **OpenAI** (https://platform.openai.com/api-keys): embeddings only (`text-embedding-3-small`). No OpenAI chat model is called.

Only the LiteLLM gateway holds the Groq and OpenAI keys. The services hold only a LiteLLM key.

## 1. Configure environment variables

Variables live in four `.env` files, each next to its `.env.example`. The root `.env` holds provider keys and app settings; each `infra/` folder owns its own secrets.

```bash
# macOS / Linux / Git Bash
for d in . infra/platform infra/langfuse infra/litellm; do cp "$d/.env.example" "$d/.env"; done
# PowerShell
foreach ($d in '.', 'infra/platform', 'infra/langfuse', 'infra/litellm') { Copy-Item "$d/.env.example" "$d/.env" }
```

Fill in every `<...>` placeholder. Generate secrets with `openssl rand -hex 32`. Hex avoids characters that break the connection URLs built from them. Don't quote values.

| Variable | File | Required | Used by | Description |
|---|---|---|---|---|
| `GROQ_API_KEY` | `.env` | yes | litellm | Groq API key |
| `GROQ_MODEL_01` | `.env` | yes | litellm | Model behind the `orchestrator-llm` alias (e.g. `openai/gpt-oss-120b`) |
| `GROQ_MODEL_02` | `.env` | yes | litellm | Model behind the `worker-llm` alias (RAG and web sub-agents, e.g. `openai/gpt-oss-20b`) |
| `OPENAI_API_KEY` | `.env` | yes | litellm | OpenAI key for embeddings |
| `TAVILY_API_KEY` | `.env` | yes | web-search-mcp | Tavily API key |
| `AGENT_REDIS_PASSWORD` | `.env` | yes | agent-redis, agent-service | Password of the agent's own Redis (conversation memory); compose refuses to start without it |
| `CHECKPOINT_TTL_MINUTES`, `MEMORY_ENABLED`, `MEMORY_TTL_DAYS` | `.env` | no | agent-service, memory-mcp | Idle conversations expire after N minutes (default 10080 = 7 days; 0 = never); long-term memory on/off (default true); long-term memory expiry in days (0 = never) |
| `DEFAULT_TENANT_ID`, `DEFAULT_USER_ID` | `.env` | no | backend, agent-service | Identity when the headers are missing (defaults `dev`, `anonymous`; `anonymous` gets no long-term memory) |
| `MEMORY_LITELLM_API_KEY` | `infra/litellm/.env` | no | memory-mcp | Optional virtual key; unset = master key |
| `CORS_ORIGINS`, `BACKEND_PORT` | `.env` | no | backend | Allowed browser origins (comma-separated); host port (default 8080) |
| `FRONTEND_PORT` | `.env` | no | demo-frontend | Host port of the Streamlit demo UI (default 8501) |
| `TRUSTED_PROXY_SECRET` | `.env` | no (yes in prod) | backend, auth-proxy | Shared secret (`openssl rand -hex 32`). Set: the backend accepts identity headers only from the auth proxy and answers 401 to everything else. Leave unset in dev so demo-frontend can call the backend directly |
| `AUTH_JWT_SECRET` or `AUTH_JWKS_URL` | `.env` | no (one of them for the proxy) | auth-proxy | How tokens are verified: an HS256 shared secret (dev, `openssl rand -hex 32`) or an identity provider's JWKS URL (production). Without either, the proxy answers 503 |
| `AUTH_JWT_AUDIENCE`, `AUTH_JWT_ISSUER`, `AUTH_TENANT_CLAIM`, `AUTH_USER_CLAIM`, `AUTH_DEFAULT_TENANT`, `AUTH_PROXY_PORT` | `.env` | no | auth-proxy | Checked `aud` / `iss`; claim names for tenant (default `tenant_id`) and user (default `sub`); tenant for tokens without the claim; dev host port (default 8090) |
| `PROMPT_CANARY` | `.env` | no (yes in prod) | litellm, agent-service | Random marker added to every system prompt; the `canary-leak` guardrail blocks any output that contains it. Generate: `openssl rand -hex 16`. Empty = off |
| `PROVENANCE_SIGNING_KEY`, `PROVENANCE_PUBLIC_KEY`, `PROVENANCE_KEY_ID` | `.env` | no (both keys yes in prod) | agent-service (signing key, key id), backend (public key) | Ed25519 key pair for signed provenance. Generate with `cd services/agent-service && uv run provenance-keygen`, then paste the printed values into `.env` yourself. Unset = answers are `unsigned`, exports show `no_key` |
| `PGVECTOR_USER`, `PGVECTOR_PASSWORD` | `.env` | no (password yes in prod) | pgvector, knowledge-mcp, ingest, memory-mcp | pgvector credentials (default `postgres` / `postgres`). Applied only when the volume is created; see [step 9](#9-production-overlay) to change them later |
| `PLATFORM_POSTGRES_PASSWORD` | `infra/platform/.env` | yes | platform-postgres, langfuse, litellm | Password of the platform Postgres (databases `langfuse` and `litellm`) |
| `REDIS_AUTH` | `infra/platform/.env` | yes | redis, langfuse, litellm | Redis password |
| `LANGFUSE_SALT`, `LANGFUSE_NEXTAUTH_SECRET` | `infra/langfuse/.env` | yes | langfuse | Random secrets |
| `LANGFUSE_ENCRYPTION_KEY` | `infra/langfuse/.env` | yes | langfuse | Exactly 64 hex characters (`openssl rand -hex 32`) |
| `CLICKHOUSE_PASSWORD` | `infra/langfuse/.env` | yes | clickhouse, langfuse | ClickHouse password |
| `SEAWEEDFS_ACCESS_KEY`, `SEAWEEDFS_SECRET_KEY` | `infra/langfuse/.env` | yes | seaweedfs, langfuse | S3 credentials for the Langfuse blob store. The `seaweedfs` container renders them into its S3 identity file (`/tmp/s3.json`) at start; there is no `s3.json` to create. |
| `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` | `infra/langfuse/.env` | yes | langfuse, agent-service, litellm | API public key of project *Project-One*; must start with `pk-lf-` |
| `LANGFUSE_INIT_PROJECT_SECRET_KEY` | `infra/langfuse/.env` | yes | langfuse, agent-service, litellm | API secret key; must start with `sk-lf-` |
| `LANGFUSE_INIT_USER_EMAIL`, `LANGFUSE_INIT_USER_PASSWORD` | `infra/langfuse/.env` | yes | langfuse | First admin user of the Langfuse UI |
| `LANGFUSE_IMAGE_TAG`, `SEAWEEDFS_IMAGE_TAG`, `LANGFUSE_PORT`, `SEAWEEDFS_S3_PORT` | `infra/langfuse/.env` | no | compose | Image pins (defaults `4`, `4.57`) and host ports (defaults 3000, 8333) |
| `LITELLM_MASTER_KEY` | `infra/litellm/.env` | yes | litellm, all clients | Admin key for the gateway (starts with `sk-`). It is also the admin UI password. |
| `LITELLM_SALT_KEY` | `infra/litellm/.env` | yes | litellm | Encrypts credentials stored in the LiteLLM DB. **Never change it** after first start. |
| `AGENT_LITELLM_API_KEY`, `KNOWLEDGE_LITELLM_API_KEY`, `MEMORY_LITELLM_API_KEY`, `BACKEND_LITELLM_API_KEY`, `FRONTEND_LITELLM_API_KEY` | `infra/litellm/.env` | no (yes in prod, except the frontend key) | agent-service, knowledge-mcp, memory-mcp, backend, demo-frontend | Per-service virtual keys, created by `infra/litellm/mint_keys.py` (see [step 6](#6-per-service-litellm-keys-optional)). Default in dev: the master key. |
| `LITELLM_IMAGE_TAG`, `LITELLM_PORT` | `infra/litellm/.env` | no | compose | Image pin (default `v1.113.2`) and host port (default 4000) |
| `PRESIDIO_IMAGE_TAG` | `infra/litellm/.env` | no | compose | Image tag of `presidio-analyzer` / `presidio-anonymizer` (default `2.2.362`) |

The root `docker-compose.yml` hands each `include` only the `.env` files it needs, for interpolation: platform reads `infra/platform/.env`; langfuse adds `infra/langfuse/.env`; litellm adds `infra/litellm/.env`; our services (`services/compose.yml`) read the langfuse and litellm files. The root `.env` is always read and wins if the same name is set twice.

All `.env` files are git-ignored, so never commit them. Compose gives each service only the variables it needs. In-network URLs (`DATABASE_URL`, `LITELLM_BASE_URL`, `LANGFUSE_BASE_URL`, `AGENT_SERVICE_URL`, `A2A_PUBLIC_URL`) are set by `services/compose.yml`. They matter only when you run a service outside Docker (see the commented lines in `.env.example`).

Langfuse **headless initialization** runs on the first start of an empty database. It creates:
- the organization **Demo-org**
- the project **Project-One**, with the two `LANGFUSE_INIT_PROJECT_*` keys
- the admin user

Changing these variables later has no effect on an existing database. Reset as described at the end of this guide.

## 2. Build and start everything

```bash
docker compose up -d --build
docker compose ps          # wait until every service shows "healthy" (first start: ~2-4 min)
```

The root `docker-compose.yml` only includes other compose files:

| File | Services |
|---|---|
| `infra/platform/compose.yml` | `platform-postgres` (Postgres 17, databases `langfuse` + `litellm`), `redis` |
| `infra/langfuse/compose.yml` | `langfuse-web`, `langfuse-worker`, `clickhouse`, `seaweedfs` and the one-shot `seaweedfs-init`, which creates the `langfuse` bucket |
| `infra/presidio/compose.yml` | `presidio-analyzer`, `presidio-anonymizer` (PII detection for the guardrails; internal only, about 1.5 GB RAM; LiteLLM waits for them) |
| `infra/litellm/compose.yml` | `litellm`, configured by `infra/litellm/config.yaml`; mounts `infra/litellm/custom_guardrails` |
| `services/compose.yml` | our services: `pgvector`, `knowledge-mcp`, `memory-mcp`, `web-search-mcp`, `agent-redis` (Redis 8 for conversation checkpoints), `agent-service`, `backend`, `demo-frontend` (Streamlit UI), and the one-shot `ingest` / `seed-prompts` (profile `tools`) |

**Startup order** follows healthchecks:
1. The datastores.
2. Presidio, Langfuse, which runs its Postgres and ClickHouse migrations on first start, and LiteLLM.
3. The MCP servers.
4. agent-service.
5. backend.
6. demo-frontend.

Data persists in named volumes: `pgdata`, `agent-redis-data`, `platform-pgdata`, `redis-data`, `clickhouse-*` and `seaweedfs-data`.

| Service | URL |
|---|---|
| demo-frontend | http://localhost:8501: the Streamlit demo UI (chat, memory, tools, scenarios, system) |
| backend | http://localhost:8080 (`/chat`, `/chat/stream`, `/export`, `/health`, `/docs`) |
| Langfuse | http://localhost:3000. Log in with `LANGFUSE_INIT_USER_EMAIL` / `_PASSWORD`. |
| LiteLLM | http://localhost:4000 (OpenAI-compatible API, `/mcp/<server>`, `/a2a/<agent>`; admin UI at `/ui`, user `admin`, password = master key) |
| SeaweedFS S3 | http://localhost:8333. The browser uses it for Langfuse media uploads. |
| agent-service (dev) | http://localhost:9999 (`/.well-known/agent-card.json`, `/health`). Bypasses the gateway. |
| pgvector (dev) | `localhost:5433`, database `vectordb`, user and password `postgres` |

The MCP servers, ClickHouse, Redis and the platform Postgres are reachable only inside the compose network.

## 3. Seed the prompts and load the knowledge base

```bash
docker compose --profile tools build   # after code changes: up --build skips these one-shot jobs
docker compose run --rm seed-prompts   # creates the 6 agent prompts (including `orchestrator-memory`) in Langfuse (label "production")
docker compose run --rm ingest         # embeds the corpus through LiteLLM into pgvector
```

If you upgraded from a version without memory, re-run `seed-prompts` once to create `orchestrator-memory`. An existing `pgdata` volume does not re-run `initdb`, so memory-mcp creates the `memorydb` database itself at startup. `seed-prompts` only creates prompts that don't exist yet, so it never overwrites edits made in the Langfuse UI. `--force` pushes the built-in defaults as a new version. Without seeding, the agent uses the same defaults built into the code (`agent_service/prompts.py`).

`ingest` reads the fictional Nimbus Robotics documents in `services/knowledge-mcp/data/*.md`, splits them, embeds them with `text-embedding-3-small` (through the gateway) and stores them in the pgvector collection `nimbus_docs`:

```
Ingested 22 chunks from 5 files: company_overview.md, engineering_handbook.md, faq.md, hr_policies.md, product_specs.md
```

Re-running recreates the collection. Run it again whenever you edit the data or change the embedding model.

## 4. Try it

**In the browser:** open http://localhost:8501 (the demo frontend). Every page has pre-canned inputs:
- **Chat:** prompts grouped as Knowledge base, Web search, Mixed, Memory, Follow-ups and Edge cases; streaming or blocking; identity presets in the sidebar (`dev/alice`, `dev/bob`, `acme/carol`, `anonymous`, and an invalid id that shows the 400); new, switch and resume conversations.
- **Memory:** browse, search, save, delete and forget the sidebar user's long-term memories.
- **Tools:** the raw knowledge-base and web-search MCP tools.
- **Scenarios:** scripted checks of memory across conversations, user and conversation isolation, multi-turn RAG, anonymous users and routing.
- **System:** backend and gateway health, and the agent card. Its examples open in Chat.

**With curl:**

```bash
curl -X POST http://localhost:8080/chat -H "content-type: application/json" \
  -H 'X-Tenant-Id: acme' -H 'X-User-Id: alice' \
  -d '{"message": "Who is the CTO of Nimbus Robotics?"}'
# -> {"answer": "...", "conversation_id": "<id>"}   reuse the id to continue the conversation
# Without the two headers the request runs as DEFAULT_TENANT_ID / DEFAULT_USER_ID (anonymous: no long-term memory).
# In dev the backend trusts these headers. In production only the auth proxy can set them (below).

curl -N -X POST http://localhost:8080/chat/stream -H "content-type: application/json" \
  -H 'X-Tenant-Id: acme' -H 'X-User-Id: alice' \
  -d '{"message": "What is the latest LangGraph release?"}'
# -> event: status ... event: answer ... event: done
```

| Question | Expected route |
|---|---|
| "How many PTO days can I carry over?" | knowledge-mcp |
| "What is the latest LangGraph release?" | web-search-mcp |
| "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA." | both |

**Check memory** (add the `-H 'X-Tenant-Id: acme' -H 'X-User-Id: <user>'` headers to each call):

1. As `alice`, send "My name is Alice" and note the `conversation_id`. Run `docker compose restart agent-service`, then ask "what's my name?" with the same id: it answers Alice (conversation memory survives a restart).
2. Send the same `conversation_id` as `bob`: the name is not known (threads are scoped by user).
3. As `alice`, send "I prefer answers in bullet points", then start a new conversation: answers use bullets. As `bob`, they do not (long-term memory).
4. Stop memory-mcp (`docker compose stop memory-mcp`): chat still works, without memories.

Each run logs the identity the agent received: `docker compose logs agent-service | grep "run identity"` shows `tenant=acme user=alice ... metadata=yes`. If it shows `metadata=no` or every user as the default, the gateway is dropping the A2A metadata (verified working with LiteLLM `v1.113.2`; re-check after bumping the image).

**Through the auth proxy** (port 8090 in dev; the only API port in production). Set `AUTH_JWT_SECRET` in the root `.env` and run `docker compose up -d auth-proxy`. Set `TRUSTED_PROXY_SECRET` as well if you want the backend to refuse direct calls:

```bash
TOKEN=$(uv run --project services/auth-proxy mint-token --tenant acme --user alice)   # HS256, 1 h
curl -X POST http://localhost:8090/chat -H "content-type: application/json" \
  -H "Authorization: Bearer $TOKEN" -d '{"message": "Which team am I on?"}'
# Identity headers sent by the client are dropped: -H 'X-User-Id: bob' still runs as alice.
# No or bad token -> 401 {"detail":"Not authenticated"}. No AUTH_* verifier set -> 503.
# With TRUSTED_PROXY_SECRET set, the same call straight to :8080 -> 401.
```

**See it in Langfuse** (http://localhost:3000, project *Project-One*):

- **Tracing:** each request is one trace named `nimbus-assistant`. Its input is the question and its output is the answer. Underneath it sit the orchestrator, tool calls, RAG graph nodes and every LLM generation. The trace's session ID is the conversation ID, so **Sessions** shows a whole conversation, including the gateway's own `chat <model>` generations with token cost.
- **Prompts:** the six prompts are listed under **Prompts**, and RAG generations link to the prompt version that produced them. Edit a prompt and promote the new version to `production`: the agent picks it up within 60 s, with no restart.

**Call the gateway directly** (`$KEY` = your master or virtual key):

```bash
curl http://localhost:4000/v1/models -H "Authorization: Bearer $KEY"        # orchestrator-llm, worker-llm, text-embedding-3-small
curl http://localhost:4000/v1/mcp/server -H "Authorization: Bearer $KEY"    # knowledge_mcp, web_search_mcp, memory_mcp
curl http://localhost:4000/a2a/nimbus-assistant/.well-known/agent-card.json -H "Authorization: Bearer $KEY"
cd services/backend && uv run backend-client --url http://localhost:4000/a2a/nimbus-assistant --api-key $KEY "Who is the CEO?"
```

Any MCP client (Claude Code, Cursor, ...) can use the MCP servers through the gateway at `http://localhost:4000/mcp/knowledge_mcp` with the header `x-litellm-api-key: Bearer <key>`. Tool names are prefixed with the server name, for example `knowledge_mcp-search_knowledge_base`.

## 5. Development (without Docker)

Each service is its own uv project. Run uv from inside the service folder:

```bash
cd services/agent-service && uv sync && uv run pytest     # offline tests, no keys needed
uv run ruff check . && uv run ruff format .                # config: ruff.toml at the repo root
```

To run a service from source:
1. Start the platform and the data: `docker compose up -d litellm langfuse-web pgvector knowledge-mcp web-search-mcp memory-mcp` (the agent uses in-process conversation memory unless you set `CHECKPOINT_BACKEND=redis` and `AGENT_REDIS_URL`).
2. Set the "outside docker" variables from `.env.example`: `LITELLM_BASE_URL=http://localhost:4000`, `LITELLM_API_KEY`, `LANGFUSE_BASE_URL=http://localhost:3000`, `LANGFUSE_PUBLIC_KEY` / `_SECRET_KEY`.
3. Run `uv run agent-service`, or `uv run chat "question"` in `services/agent-service`, which talks to the agent directly and is traced too.

LiteLLM reaches the MCP servers by their compose names, so keep those in Docker. `uv run backend-client "question"` in `services/backend` talks to the agent over A2A.

The demo UI from source: in `services/demo-frontend`, run `uv run demo-frontend` (http://localhost:8501; add `--server.port 8600` if the container already uses 8501). It calls `BACKEND_URL` (default `http://localhost:8080`) and the gateway with `FRONTEND_LITELLM_API_KEY`, falling back to `LITELLM_API_KEY`.

LangGraph Studio: from `services/agent-service`, run `uvx --from "langgraph-cli[inmem]" langgraph dev`. It loads `langgraph.json` (`make_graph`, no checkpointer, because the platform persists state).

## 6. Per-service LiteLLM keys (optional)

By default every service uses the master key. To give each service its own key, with its own spend tracking, limits and access list, use `infra/litellm/mint_keys.py`. It applies the policies in `infra/litellm/key_policies.json`:

| Key (`infra/litellm/.env`) | Models | MCP servers | Agents | Limits |
|---|---|---|---|---|
| `AGENT_LITELLM_API_KEY` | `orchestrator-llm`, `worker-llm` | all three | none | 120 rpm, 500k tpm, $20 / 30 days |
| `KNOWLEDGE_LITELLM_API_KEY` | `text-embedding-3-small` | none | none | 300 rpm, $5 / 30 days |
| `MEMORY_LITELLM_API_KEY` | `text-embedding-3-small` | none | none | 300 rpm, $5 / 30 days |
| `BACKEND_LITELLM_API_KEY` | none | none | `nimbus-assistant` | 60 rpm |
| `FRONTEND_LITELLM_API_KEY` | none | all three | `nimbus-assistant` | 60 rpm |

```bash
uv run --no-project python infra/litellm/mint_keys.py --dry-run   # show the payloads, change nothing
export LITELLM_MASTER_KEY=sk-...    # your master key, typed into the shell (the script never reads .env)
uv run --no-project python infra/litellm/mint_keys.py             # prints ENV_VAR=sk-... for new keys
```

Paste the printed lines into `infra/litellm/.env`, then run `docker compose up -d`. Then check that each key reaches exactly what its policy allows. The script probes the gateway with every key exported in your shell, makes no model calls and changes nothing:

```bash
export AGENT_LITELLM_API_KEY=sk-... BACKEND_LITELLM_API_KEY=sk-...   # the keys you just pasted (any subset)
uv run --no-project python infra/litellm/check_keys.py                # PASS / FAIL per model, MCP server, agent and limit
```

Running `mint_keys.py` again updates the policies of existing keys in place (the keys don't change), so edit `key_policies.json` and re-run it to change a limit. MCP server and agent names are resolved to the gateway's ids. Guardrails are not per key: they apply to every key (step 7).

## 7. Guardrails

The gateway checks every call with the guardrails in `infra/litellm/config.yaml` (`guardrails:`, LiteLLM's built-in content filter). No setup is needed. They load when `litellm` starts:
- Card numbers, IBANs, passports and API keys in what the model is sent are blocked. Emails and phone numbers are masked.
- Prompt-injection and jailbreak phrases are blocked, both in user input and in MCP tool results.
- Harmful content and secrets in model output are blocked.
- Card numbers, IBANs and API keys in MCP tool **arguments** are blocked (`mcp-args-secrets`), so nobody can write them into memory-mcp, not even the demo-frontend Memory page.

A blocked chat returns HTTP 422 with `{"detail": "Sorry, I can't help with that request.", "code": "policy_blocked"}`. The reason is never shown to the user; it is in `docker compose logs agent-service` ("Run blocked by guardrail: ...") and on the Langfuse trace (level WARNING). To try it, use the **Guardrails: blocked** and **Guardrails: allowed** prompt groups on the demo-frontend Chat page, or the Guardrails scenario:

```bash
curl -s -X POST localhost:8080/chat -H 'content-type: application/json' \
  -d '{"message":"My card number is 4111 1111 1111 1111. Can I pay with it?"}'
# {"detail":"Sorry, I can't help with that request.","code":"policy_blocked"}
```

Beyond the content filter, the gateway also runs:
- **Presidio** (`input-pii-highrisk`): blocks US SSN, passport, bank number, medical licence, NHS number and crypto addresses in input; masks IP addresses. `pii-ner-logs` masks names and places in logs only.
- **OpenAI moderation** (`content-safety-input` / `-output`, uses the gateway's `OPENAI_API_KEY`): harmful content in and out.
- **Custom guardrails**: `invisible-unicode` strips zero-width, bidi and tag characters; `canary-leak` blocks output that contains `PROMPT_CANARY`.

Inspect and test them on the gateway (master key):

```bash
curl -s localhost:4000/guardrails/list -H "Authorization: Bearer $LITELLM_MASTER_KEY"   # 11 guardrails
curl -s -X POST localhost:4000/guardrails/apply_guardrail -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'content-type: application/json' \
  -d '{"guardrail_name":"input-pii-highrisk","text":"My SSN is 536-90-4399","language":"en"}'
curl -s -X POST localhost:8080/chat -H 'content-type: application/json' \
  -d '{"message":"My social security number is 536-90-4399"}'   # 422 policy_blocked
```

Clients of the gateway see HTTP 400 with `Content blocked: ...`, `Blocked entity detected: <ENTITY> by Guardrail: <name>. ...` or `Violated OpenAI moderation policy`.

**AI provenance.** Every answer carries `ai_generated: true` and a signed `provenance` record (response header `X-AI-Generated: true`). Export an answer and check the signature:

```bash
curl -s -X POST localhost:8080/export -H 'content-type: application/json' \
  -d '{"answer":"<answer text>","provenance":<record from /chat>,"format":"pdf"}' -o answer.pdf
# the same call with an edited answer -> 400 {"detail":"Provenance check failed","code":"provenance_invalid"}
```

The demo frontend shows an AI badge under each answer and an Export menu (Markdown, PDF, DOCX).

After editing the rules, run `docker compose restart litellm`.

## 8. Code quality with SonarQube (optional, local only)

`infra/sonarqube` runs a local **SonarQube Community Build** (http://localhost:9000) with its own Postgres. It analyses the six Python services, one SonarQube project per service (`nimbus-<service>`), with test coverage (pytest-cov) and the Ruff findings imported. It is a **separate compose project**: the root `docker-compose.yml` does not include it, so the app stack never needs its `.env`. There is no CI. Community Build analyses a single branch, so each scan replaces the previous one.

1. Copy `infra/sonarqube/.env.example` to `infra/sonarqube/.env` and set `SONAR_DB_PASSWORD` (`openssl rand -hex 16`).
2. Start it (about 2 GB of RAM; the first start takes 1–2 min):
   ```bash
   docker compose -f infra/sonarqube/compose.yml up -d --wait
   curl -s localhost:9000/api/system/status    # {"status":"UP",...}
   ```
   Elasticsearch runs without mmap (`SONAR_SEARCH_JAVAADDITIONALOPTS`), so Docker Desktop doesn't need the `vm.max_map_count` sysctl.
3. Open http://localhost:9000 and log in as `admin` / `admin`; you must change the password. Under **My Account > Security**, generate a token of type **Global Analysis Token** and put it in `infra/sonarqube/.env` as `SONAR_TOKEN`. The token is shown only once. No restart is needed, because the scanner reads it on each run. Or create it with the API:
   ```bash
   curl -s -u 'admin:<your password>' -X POST localhost:9000/api/user_tokens/generate \
     -d name=local-scan -d type=GLOBAL_ANALYSIS_TOKEN      # {"token":"sqa_...", ...}
   ```
4. Scan (from the repo root, in Git Bash or another POSIX shell). On Windows, open a **Git Bash** terminal (in VS Code: the terminal dropdown, then *Git Bash*). `bash` typed in PowerShell may start WSL, which has no `uv`.
   ```bash
   bash scripts/sonar-scan.sh                     # every service with a sonar-project.properties
   bash scripts/sonar-scan.sh backend memory-mcp  # only these
   ```
   For each service the script runs `uv run pytest --cov --cov-report=xml` (offline, as usual) and `uv run ruff check --output-format=json` (paths rewritten relative to the service). It then runs the `sonar-scanner` container (compose profile `scan`) in that service's folder, with the service's `.venv` hidden behind an empty volume. On a Windows bind mount the sensors' folder walk otherwise takes about 40 s each. All six services take about 2.5 min. Each service ends with `EXECUTION SUCCESS`, and the script prints `done: http://localhost:9000/projects`.
5. Read the results at http://localhost:9000/projects. It lists one project per service (`nimbus / <service>`) with its quality gate, bugs, vulnerabilities, code smells, coverage and duplications. Inside a project:
   - **Issues**: every finding. Ruff findings are external issues; filter by the rule repository *ruff*.
   - **Security Hotspots**: code to review for security.
   - **Measures > Coverage**: coverage per file. Open a file to see covered and uncovered lines.
   - **Code**: the source with issues inline.

Per-service config: `services/<name>/sonar-project.properties` (sources `src`, tests `tests`, Python 3.13, report paths) and `[tool.coverage.run] relative_files = true` in its `pyproject.toml`. The relative paths let the Linux scanner container match the coverage files. Report files (`coverage.xml`, `ruff-report.json`, `.scannerwork/`) are git-ignored. Stop it with `docker compose -f infra/sonarqube/compose.yml down`; add `-v` to delete its data, which also deletes the admin password and tokens.

## 9. Production overlay

`compose.prod.yml` layers production settings over the normal stack (Docker Compose ≥ 2.24):

```bash
docker compose -f docker-compose.yml -f compose.prod.yml up -d --build
```

What changes:
- **One public API port.** auth-proxy listens on `BACKEND_PORT` (8080). The backend, agent-service (9999) and pgvector (5433) have no host ports.
- **Required settings.** Compose stops before starting anything if one of these is missing:
  - `AGENT_`, `KNOWLEDGE_`, `MEMORY_` and `BACKEND_LITELLM_API_KEY`, minted in [step 6](#6-per-service-litellm-keys-optional). There is no master-key fallback.
  - `TRUSTED_PROXY_SECRET`.
  - `PGVECTOR_PASSWORD`.
  - `PROVENANCE_SIGNING_KEY`, `PROVENANCE_PUBLIC_KEY` and `PROMPT_CANARY` (see step 1).
- **Identity** comes only from tokens. Set `AUTH_JWKS_URL` (plus `AUTH_JWT_ISSUER` / `AUTH_JWT_AUDIENCE`) to your identity provider. Map its claims with `AUTH_TENANT_CLAIM` / `AUTH_USER_CLAIM`, or use `AUTH_DEFAULT_TENANT` for a single-tenant setup. The HS256 `AUTH_JWT_SECRET` and `mint-token` are for dev.
- **demo-frontend is not started** (profile `demo`). It has no login and its key can read any user's memories.
- LiteLLM (4000), Langfuse (3000) and SeaweedFS (8333) keep their ports. Put them on a private network or behind your own ingress.

**pgvector password on an existing volume.** `PGVECTOR_PASSWORD` is applied only when the data volume is first created. To change it on an existing one, do this before restarting with the new value:

```bash
docker compose exec pgvector psql -U postgres -c "ALTER USER postgres PASSWORD '<new password>';"
# then set PGVECTOR_PASSWORD=<new password> in .env and: docker compose up -d
```

Check the overlay without starting it: `docker compose -f docker-compose.yml -f compose.prod.yml config --quiet`. It prints only missing variables, never values.

## Changing models or providers

Edit `infra/litellm/config.yaml` and restart the gateway (`docker compose restart litellm`). The services only know the aliases `orchestrator-llm`, `worker-llm` and `text-embedding-3-small`, so you never change code to switch provider. Changing the upstream **embedding** model changes the vector space, so re-run `ingest` afterwards.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `variable is not set` / `required variable ... is missing` when running compose | A `.env` is missing the named variable. Check the table in step 1 for which file it belongs in, and copy it from that folder's `.env.example`. A missing `infra/*/.env` file fails with `env file ... not found`. |
| `ConfigError: Environment variable X is not set` | Same, when running outside Docker; or the value still holds the `<...>` placeholder. |
| `platform-postgres` unhealthy on the very first start | First-time init is slow on Docker Desktop. Run `docker compose up -d` again; the healthcheck allows 2 min. |
| Langfuse login fails / no project *Project-One* | Headless init only runs on an empty database. Reset the volumes (see below) after changing `LANGFUSE_INIT_*`. |
| Traces missing in Langfuse | Ingestion is asynchronous (about 10-60 s). Check `docker compose logs langfuse-worker`, and that `LANGFUSE_INIT_PROJECT_*` keys match the project's keys. |
| `ingest` / `seed-prompts` fails with an old error (e.g. asks for `OPENAI_API_KEY`) | Their images are in the `tools` profile, so `docker compose up --build` doesn't rebuild them. Run `docker compose --profile tools build ingest seed-prompts`. |
| Agent answers "could not find information" for a Nimbus question | Run `docker compose run --rm ingest`; the collection is empty. |
| `/chat` returns 502 | agent-service is down, or the agent run failed. Check `docker compose logs agent-service litellm`; a 401 from Groq or OpenAI means a wrong provider key in the root `.env`. |
| `/chat` returns 422 with `code: policy_blocked` | A guardrail declined the request (step 7). The rule is in `docker compose logs agent-service` (`Run blocked by guardrail: ...`). |
| A normal question is declined (false positive) | Find the rule in the agent-service log, then remove or narrow that pattern or category in `infra/litellm/config.yaml` (`guardrails:`) and `docker compose restart litellm`. |
| `/chat` fails for every request and `presidio-analyzer` is unhealthy or restarting | The Presidio guardrails fail closed. Check `docker compose ps` and `docker compose logs presidio-analyzer`; it needs about 1.5 GB RAM and up to a minute to load its model. |
| Chat or embeddings fail with an OpenAI moderation error | `content-safety-*` calls OpenAI with the gateway's `OPENAI_API_KEY`; a wrong key or a rate limit fails the request. |
| `Blocked entity detected: <ENTITY>` / `Violated OpenAI moderation policy` in logs | A Presidio or moderation guardrail declined the input (the client still gets 422 `policy_blocked`). Tune `pii_entities_config` or thresholds in `infra/litellm/config.yaml`. |
| Export returns 400 `provenance_invalid` | The answer text or the record was changed, or `PROVENANCE_PUBLIC_KEY` does not match the signing key. Status `unsigned` / `no_key` means a key is missing. |
| `/chat` returns 504 | The agent took longer than `AGENT_TIMEOUT_SECONDS` (default 120). |
| HTTP 429 from Groq | Free-tier rate limit. LiteLLM retries twice and falls back from `worker-llm` to `orchestrator-llm`; otherwise wait a minute. |
| 401 from LiteLLM | The service's LiteLLM key is wrong or lacks access to the model, MCP server or agent. Run `check_keys.py` (step 6). |
| backend answers 401 `Not authenticated` | `TRUSTED_PROXY_SECRET` is set, so the backend only accepts calls through the auth proxy. Use port 8090 with a token, or unset the secret in dev (demo-frontend calls the backend directly). |
| auth-proxy answers 401 | Missing, expired or invalid token, or the wrong audience or issuer. The reason is in `docker compose logs auth-proxy` (`Rejected /chat: ...`). |
| auth-proxy answers 503 `Auth is not configured` | Neither `AUTH_JWT_SECRET` nor `AUTH_JWKS_URL` is set. |
| knowledge-mcp / memory-mcp can't log in to pgvector after setting `PGVECTOR_PASSWORD` | The volume still has the old password. Run `ALTER USER` as in step 9, or reset the volume. |
| Dimension mismatch after changing the embedding model | Re-run ingest to rebuild the collection. |
| `port is already allocated` | Another program uses a host port. Set `BACKEND_PORT`, `LANGFUSE_PORT`, `LITELLM_PORT` or `SEAWEEDFS_S3_PORT`. |
| `AGENT_REDIS_PASSWORD` is required | Set it in the root `.env` (`openssl rand -hex 32`). |
| memory-mcp fails locally on Windows with an event-loop error | It switches to a selector event loop in `main()`; run it with `uv run memory-mcp`, not through another launcher. |
| `sonar-scan.sh`: `Not authorized` / 401 from the scanner | `SONAR_TOKEN` in `infra/sonarqube/.env` is missing, revoked or not a Global Analysis Token (setup step 8). |
| SonarQube shows 0% coverage | `coverage.xml` was written with absolute paths: check `relative_files = true` under `[tool.coverage.run]` in that service's `pyproject.toml`. |
| `sonarqube` exits soon after start | Usually too little memory for Docker; check `docker compose -f infra/sonarqube/compose.yml logs sonarqube`. |
| `Connection refused` on port 5433 | Docker isn't running, or pgvector isn't started. |

## Reset everything

```bash
docker compose down -v     # stops all services and deletes ALL volumes (app data, traces, prompts, keys)
docker compose up -d --build
docker compose run --rm seed-prompts && docker compose run --rm ingest
```
