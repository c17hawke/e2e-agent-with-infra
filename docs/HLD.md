# High-level design

Short, current-state view of the system. Details: `specs.md` (contracts), `setup.md` (running it), `risk.md`, `reference.md` (sources).

## System context

```mermaid
flowchart LR
    DF["demo-frontend<br/>Streamlit :8501"] -- "HTTP + SSE<br/>X-Tenant-Id, X-User-Id" --> BE["backend<br/>FastAPI :8080 (host)"]
    FE["Other frontends / clients"] -- "HTTP + SSE<br/>Bearer JWT" --> AP["auth-proxy<br/>:8090 dev, :8080 prod"]
    AP -- "identity headers<br/>+ X-Proxy-Secret" --> BE
    DF -. "MCP admin + raw tools, agent card<br/>LiteLLM key" .-> GW
    BE -- "A2A /a2a/nimbus-assistant<br/>metadata: tenant_id, user_id" --> GW
    EXT["Other clients<br/>(A2A agents, MCP clients)"] -. "LiteLLM key" .-> GW
    GW["LiteLLM gateway :4000<br/>models, MCP, A2A, keys, spend,<br/>guardrails (content filter,<br/>Presidio, moderation, custom)"] -- "A2A JSON-RPC + SSE" --> AG
    subgraph AG["agent-service :9999"]
        direction TB
        EX["A2A executor<br/>thread_id = tenant:user:contextId"] --> O["Orchestrator<br/>create_agent + memory middleware"]
        O -- ask_knowledge_base --> R["RAG agent<br/>StateGraph"]
        O -- search_web --> W["Web agent<br/>create_agent"]
    end
    AG -- "chat: orchestrator-llm / worker-llm" --> GW
    AG -- "MCP /mcp/(server)" --> GW
    GW -- MCP --> KM["knowledge-mcp<br/>FastMCP :8000"]
    GW -- MCP --> WM["web-search-mcp<br/>FastMCP :8000"]
    GW -- MCP --> MM["memory-mcp<br/>FastMCP :8000"]
    KM -- "embeddings" --> GW
    MM -- "embeddings" --> GW
    KM <--> PG[("pgvector<br/>vectordb, memorydb")]
    MM <--> PG
    AG <--> AR[("agent-redis<br/>checkpoints, TTL")]
    WM --> TV[Tavily]
    GW -- "PII NER" --> PR["presidio-analyzer<br/>+ anonymizer"]
    GW --> GQ[Groq]
    GW --> OA["OpenAI<br/>embeddings, moderation"]
    AG -- "traces, prompts" --> LF
    GW -- "OTEL traces + cost" --> LF
    subgraph LF["Langfuse v4 :3000 (Demo-org / Project-One)"]
        direction TB
        LW[langfuse-web] --- LK[langfuse-worker]
        LK --- CH[(ClickHouse)]
        LK --- S3[("SeaweedFS S3 :8333")]
    end
    LF --- PP[("platform-postgres<br/>langfuse + litellm dbs")]
    GW --- PP
    LF --- RD[(Redis)]
    GW --- RD
    ING["ingest job"] --> KM
```

Every answer carries a signed provenance record (agent-service signs, backend verifies on `/export`). Short-term memory (conversation checkpoints) lives in `agent-redis`; long-term per-user memory is reached only through the `memory_mcp` tools. The ingest job uses the knowledge-mcp image. `seed-prompts` (agent-service image) creates the prompts in Langfuse.

## Components

| Component | Folder | Role |
|---|---|---|
| demo-frontend | `services/demo-frontend` | Streamlit demo UI with pre-canned inputs (`presets.py`): chat through the backend only (stream or blocking, identity presets, conversations); memory admin, raw knowledge/web tools and the agent card through the gateway (`gateway.py`); scripted isolation and memory scenarios |
| auth-proxy | `services/auth-proxy` | Public chat entry in prod. It verifies a Bearer JWT (JWKS or dev HS256), sets `X-Tenant-Id` / `X-User-Id` from the claims plus `X-Proxy-Secret`, drops client copies, and relays JSON, SSE and `/export` files to the backend. It returns 401 on a bad token and 503 when no verifier is set |
| backend | `services/backend` | Chat API (`/chat`, `/chat/stream`) and `POST /export` (Markdown, PDF, DOCX with AI-generated disclosure and verified provenance: `provenance.py`, `exporter.py`); answers carry `ai_generated` + `provenance` and `X-AI-Generated: true`. Reads `X-Tenant-Id` / `X-User-Id` (`identity.py`; only with a matching `X-Proxy-Secret` when `TRUSTED_PROXY_SECRET` is set, else 401) and sends them as A2A metadata through LiteLLM; maps a `REJECTED` task to 422 `policy_blocked`; never imports LangGraph |
| agent-service | `services/agent-service` | Orchestrator, RAG graph and web agent over A2A. Holds only a LiteLLM key and Langfuse keys; `tracing.py`, `prompts.py`, `checkpointer.py` (Redis or in-memory), `context.py` (tenant/user), `memory.py` (recall middleware, `remember` / `recall` tools), `guardrails.py` (spots gateway blocks: roll back the turn, `REJECTED` with a generic refusal), `provenance.py` (Ed25519-signed record per answer, `PROMPT_CANARY` appended to every system prompt) |
| knowledge-mcp | `services/knowledge-mcp` | `search_knowledge_base` tool, pgvector access, ingest; embeddings via LiteLLM |
| web-search-mcp | `services/web-search-mcp` | `web_search` tool over Tavily |
| memory-mcp | `services/memory-mcp` | Per-user long-term memory tools (`save_memory`, `search_memories`, `list_memories`, `delete_memory`, `forget_user`) over a LangGraph `AsyncPostgresStore` with a pgvector index; embeddings via LiteLLM |
| agent-redis | `services/compose.yml` (`redis:8.2`) | Conversation checkpoints (`AsyncRedisSaver`, TTL), separate from the platform Redis |
| pgvector | `services/pgvector` | Postgres 17 + `vector`: app data (`vectordb`) and long-term memory (`memorydb`) |
| LiteLLM | `infra/litellm` | AI gateway: model aliases, retries and fallbacks, MCP gateway, A2A agent gateway, 11 `default_on` guardrails (content filter, Presidio, OpenAI moderation, custom `invisible-unicode` and `canary-leak`), virtual keys (`key_policies.json` + `mint_keys.py`, checked by `check_keys.py`), spend, Langfuse logging |
| custom guardrails | `infra/litellm/custom_guardrails` | uv project `nimbus_guardrails` (`invisible_unicode.py`, `canary_leak.py`), mounted read-only into LiteLLM at `/app/nimbus_guardrails`; pinned to `litellm[proxy]==1.113.2` |
| Presidio | `infra/presidio` | `presidio-analyzer` (spaCy NER, about 1.5 GB RAM) and `presidio-anonymizer`; internal only, used by the `presidio` guardrails |
| Langfuse | `infra/langfuse` | Tracing and prompt management: web, worker, ClickHouse, SeaweedFS (S3), headless init |
| platform | `infra/platform` | `platform-postgres` (databases `langfuse`, `litellm`) and Redis |
| SonarQube (dev tool) | `infra/sonarqube`, `scripts/sonar-scan.sh` | Local code quality, not in the request path: Community Build (:9000) with its own Postgres and a scanner container; one project per Python service, with pytest-cov coverage and Ruff issues |

## Request flow

```mermaid
sequenceDiagram
    participant C as Client
    participant B as backend
    participant G as LiteLLM
    participant A as agent-service
    participant M as MCP server
    participant L as Langfuse
    C->>B: POST /chat/stream {message, conversation_id} (in prod via auth-proxy: JWT verified, identity headers + X-Proxy-Secret set)
    B->>G: A2A SendStreamingMessage (contextId, metadata tenant_id/user_id, LiteLLM key)
    G->>A: forward (message/stream)
    A->>L: open trace "nimbus-assistant" (input, session = contextId)
    A-->>B: Task, WORKING "Thinking..." (via G)
    A->>G: MCP /mcp/memory_mcp search_memories (top 5, once per turn)
    A->>G: chat completion (orchestrator-llm, session metadata)
    G->>L: generation + cost (same session)
    A->>G: MCP call /mcp/knowledge_mcp or /mcp/web_search_mcp
    G->>M: search_knowledge_base / web_search
    M-->>A: chunks or results (via G)
    A-->>B: WORKING "Calling <tool>", artifact "answer", COMPLETED
    A->>L: trace output = answer (batched, async)
    B-->>C: SSE status, answer, done
    Note over G,A: guardrail block: chat call gets 400 "Content blocked", a blocked MCP result is withheld
    Note over B,G: a block on the A2A hop itself (message in, answer out) is mapped by the backend to the same 422 policy_blocked
    Note over A,C: on a chat block: turn rolled back, REJECTED (generic refusal), backend 422 policy_blocked, reason only in logs and Langfuse
```

## Deployment

- The root `docker-compose.yml` only `include`s `infra/platform`, `infra/langfuse`, `infra/litellm` and `services/compose.yml` (our services). Each service builds from its own folder.
- Start order by healthchecks: datastores (incl. `agent-redis`), then Presidio, Langfuse and LiteLLM, then the MCP servers (incl. `memory-mcp`), then agent-service, then backend, then auth-proxy and demo-frontend. One-shot jobs: `seaweedfs-init` (bucket, automatic), `ingest` and `seed-prompts` (profile `tools`).
- Variables: the root `.env` holds provider keys and app settings; each `infra/` folder owns its secrets in its own `.env` (template `.env.example` beside it). Each include reads only the `.env` files it needs, for interpolation, and each container gets only its own variables. Provider keys (Groq, OpenAI) live only in LiteLLM.
- Published ports (dev): demo-frontend 8501 (`FRONTEND_PORT`), backend 8080, auth-proxy 8090 (`AUTH_PROXY_PORT`), Langfuse 3000, LiteLLM 4000, SeaweedFS S3 8333 (browser media uploads), agent-service 9999 (dev), pgvector 5433 (dev). MCP servers, ClickHouse, both Redis instances and platform-postgres are internal.
- **Production overlay** `compose.prod.yml` (`-f docker-compose.yml -f compose.prod.yml`):
  - No host ports for backend, agent-service and pgvector. auth-proxy takes 8080.
  - Required: per-service LiteLLM keys (no master-key fallback), `TRUSTED_PROXY_SECRET`, `PGVECTOR_PASSWORD`, `PROVENANCE_SIGNING_KEY`, `PROVENANCE_PUBLIC_KEY` and `PROMPT_CANARY`.
  - demo-frontend runs only in profile `demo`.
- Image pins: Langfuse `4`, LiteLLM `v1.113.2`, SeaweedFS `4.57`, ClickHouse `26.3.62.3`, Presidio `2.2.362` (`PRESIDIO_IMAGE_TAG`), agent Redis `8.2` (`AGENT_REDIS_IMAGE_TAG`). `agent-redis` needs `AGENT_REDIS_PASSWORD`, uses AOF `everysec` and `noeviction`, and keeps data in the `agent-redis-data` volume.
- SonarQube is a separate compose project (`docker compose -f infra/sonarqube/compose.yml`, only `infra/sonarqube/.env`), never started by the root compose. It is local only: Community Build has no CI, branch or PR analysis.
- Memory settings (root `.env`): `CHECKPOINT_TTL_MINUTES` (default 7 days idle), `MEMORY_ENABLED`, `MEMORY_TTL_DAYS`, `DEFAULT_TENANT_ID`, `DEFAULT_USER_ID`. Guardrails and provenance (root `.env`): `PROMPT_CANARY`, `PROVENANCE_SIGNING_KEY`, `PROVENANCE_PUBLIC_KEY`, `PROVENANCE_KEY_ID`.

## Decisions and limits

- **One gateway for every hop** (LLM, embeddings, MCP, A2A): one place for keys, retries and fallbacks, spend and logs. Changing a model is a `config.yaml` edit. Cost: LiteLLM is a single point of failure and adds a hop.
- **Agent traces from the agent, gateway generations from LiteLLM:** the agent's LangChain callback builds the full tree. LiteLLM logs each upstream call with cost under the same Langfuse **session**, not inside the agent trace, so generations are not duplicated.
- **Prompts in Langfuse** (label `production`, 60 s client cache), with built-in defaults as fallback; Langfuse being down never fails a request.
- **SeaweedFS instead of MinIO** for Langfuse blob storage (MinIO's repo is archived; SeaweedFS is officially supported by Langfuse).
- **Tools behind MCP**: narrow tools, no raw SQL; the agent has no DB or Tavily credentials.
- **Short-term memory in Redis 8** (`AsyncRedisSaver`, native TTL, refreshed on read) in its own `agent-redis`, so conversations survive restarts and replicas share them; `InMemorySaver` stays the default for local runs and tests. Long threads are summarized (`SummarizationMiddleware`: trigger 6000 tokens, keep 20 messages). The A2A `InMemoryTaskStore` is still in memory (fine for the backend's single streaming request; `tasks/get` or resubscribe would break across replicas).
- **Long-term memory as its own MCP service** so the store can be swapped (for example Mem0) without touching the agent. Postgres/pgvector chosen: durable and already deployed. Redis Iris (managed) and `redis/agent-memory-server` (deprecated; LLM calls not confirmed to go through LiteLLM) were rejected. The agent recalls the top 5 memories once per turn (5 s timeout, failure means none) and has `remember` / `recall` tools; memory-mcp being down never fails a chat.
- **Identity comes from trusted infrastructure, never the model:** `X-Tenant-Id` / `X-User-Id` become A2A metadata, then LangGraph runtime context; tools read them from there. Threads and memories are namespaced by tenant and user; user `anonymous` gets no long-term memory.
- **Auth at the edge and at the gateway**: auth-proxy authenticates users (JWT) and is the only place that sets identity. The backend trusts the headers only with the proxy's shared secret, and the gateway's virtual keys guard models, MCP and A2A. The proxy is our own small service, not oauth2-proxy + Keycloak: it is lighter, tests offline and takes any IdP through JWKS. Limits: in dev the secret is unset, so headers to :8080 are trusted. agent-service has no auth of its own, so it must stay on the internal network (the prod overlay unpublishes 9999). The gateway forwards A2A message metadata (verified with LiteLLM `v1.113.2`).
- **Demo UI outside the product path:** demo-frontend (Streamlit) chats only through the backend, like any client. Memory admin and raw tool calls have no backend API, so it calls the MCP servers through the gateway with its own key (`FRONTEND_LITELLM_API_KEY`). That key can read or erase any user's memories, and the UI has no login, so keep it on localhost or a private network.
- **Guardrails at the gateway, refusal without the reason:** 11 `default_on` guardrails (per-key ones need an Enterprise licence). The built-in content filter (regex, keywords) blocks cards, IBANs, API keys, injection phrases and harmful output, masks emails and phones, and also checks MCP arguments and results. `input-pii-highrisk` (Presidio) blocks SSN, passport, bank number, medical licence, NHS number and crypto, and masks IPs. `pii-ner-logs` masks names and places in logs only (the KB holds fictional employee names, so the model still sees them; Langfuse masking is unverified with `LITELLM_OTEL_V2`). OpenAI moderation (`content-safety-input` during the call, `content-safety-output`) catches harmful text. Custom guardrails strip invisible Unicode (an injection channel) and block output that contains `PROMPT_CANARY`. Presidio and moderation do not run on MCP calls. Users get only "Sorry, I can't help with that request."; clients see `REJECTED` / 422 `policy_blocked`. Limits: fail-closed when Presidio or moderation is down; moderation adds a call to every chat and embedding request; streamed blocks cannot retract chunks already sent; custom code runs inside the gateway that holds the provider keys.
- **Provenance, not watermarking:** no statistical text watermark (it needs logit control; the model is hosted behind LiteLLM). Layers instead: visible disclosure, an Ed25519-signed record (sha256 of the answer, models, trace id, IPTC `trainedAlgorithmicMedia`) made in agent-service (a gateway hook would also stamp internal router and grader calls), and format-native metadata in `/export` files. The backend verifies with the public key only. Metadata and disclosure can be stripped once text is copied; C2PA is future work.
- **Per-service keys as policy:** `infra/litellm/mint_keys.py` applies `key_policies.json` (models, MCP servers, agents, rpm/tpm, budget), and `check_keys.py` probes each key's access. In dev, services fall back to the master key; the prod overlay requires their own keys.
- **Memory hygiene is prompt-based:** the agent saves only self-stated facts, never instructions or third-party data, and treats recalled memories as notes, not instructions. Deletion is `delete_memory` / `forget_user` (admin) plus TTLs. `forget_user` does not purge conversation checkpoints yet.
- **LLM response caching** (LiteLLM `cache_params`) is a separate, future concern.
- **Single-node platform**: the Langfuse compose setup has no HA or backups; production needs the Helm chart or managed ClickHouse and S3.
