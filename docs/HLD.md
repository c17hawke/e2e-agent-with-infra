# High-level design

Short, current-state view of the system. Details: `specs.md` (contracts), `setup.md` (running it), `risk.md`, `reference.md` (sources).

## System context

```mermaid
flowchart LR
    FE[Frontend / curl] -- "HTTP + SSE" --> BE["backend<br/>FastAPI :8080 (host)"]
    BE -- "A2A /a2a/nimbus-assistant" --> GW
    EXT["Other clients<br/>(A2A agents, MCP clients)"] -. "LiteLLM key" .-> GW
    GW["LiteLLM gateway :4000<br/>models, MCP, A2A, keys, spend"] -- "A2A JSON-RPC + SSE" --> AG
    subgraph AG["agent-service :9999"]
        direction TB
        EX["A2A executor<br/>contextId = thread_id = Langfuse session"] --> O["Orchestrator<br/>create_agent + InMemorySaver"]
        O -- ask_knowledge_base --> R["RAG agent<br/>StateGraph"]
        O -- search_web --> W["Web agent<br/>create_agent"]
    end
    AG -- "chat: orchestrator-llm / worker-llm" --> GW
    AG -- "MCP /mcp/(server)" --> GW
    GW -- MCP --> KM["knowledge-mcp<br/>FastMCP :8000"]
    GW -- MCP --> WM["web-search-mcp<br/>FastMCP :8000"]
    KM -- "embeddings" --> GW
    KM <--> PG[("pgvector")]
    WM --> TV[Tavily]
    GW --> GQ[Groq]
    GW --> OA["OpenAI<br/>text-embedding-3-small"]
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

The ingest job uses the knowledge-mcp image. `seed-prompts` (agent-service image) creates the prompts in Langfuse.

## Components

| Component | Folder | Role |
|---|---|---|
| backend | `services/backend` | Chat API (`/chat`, `/chat/stream`). Calls the agent over A2A through LiteLLM; never imports LangGraph |
| agent-service | `services/agent-service` | Orchestrator, RAG graph and web agent over A2A. Holds only a LiteLLM key and Langfuse keys; `tracing.py`, `prompts.py` |
| knowledge-mcp | `services/knowledge-mcp` | `search_knowledge_base` tool, pgvector access, ingest; embeddings via LiteLLM |
| web-search-mcp | `services/web-search-mcp` | `web_search` tool over Tavily |
| pgvector | `services/pgvector` | Postgres 17 + `vector`: app data only |
| LiteLLM | `infra/litellm` | AI gateway: model aliases, retries and fallbacks, MCP gateway, A2A agent gateway, virtual keys, spend, Langfuse logging |
| Langfuse | `infra/langfuse` | Tracing and prompt management: web, worker, ClickHouse, SeaweedFS (S3), headless init |
| platform | `infra/platform` | `platform-postgres` (databases `langfuse`, `litellm`) and Redis |

## Request flow

```mermaid
sequenceDiagram
    participant C as Client
    participant B as backend
    participant G as LiteLLM
    participant A as agent-service
    participant M as MCP server
    participant L as Langfuse
    C->>B: POST /chat/stream {message, conversation_id}
    B->>G: A2A SendStreamingMessage (contextId, LiteLLM key)
    G->>A: forward (message/stream)
    A->>L: open trace "nimbus-assistant" (input, session = contextId)
    A-->>B: Task, WORKING "Thinking..." (via G)
    A->>G: chat completion (orchestrator-llm, session metadata)
    G->>L: generation + cost (same session)
    A->>G: MCP call /mcp/knowledge_mcp or /mcp/web_search_mcp
    G->>M: search_knowledge_base / web_search
    M-->>A: chunks or results (via G)
    A-->>B: WORKING "Calling <tool>", artifact "answer", COMPLETED
    A->>L: trace output = answer (batched, async)
    B-->>C: SSE status, answer, done
```

## Deployment

- The root `docker-compose.yml` only `include`s `infra/platform`, `infra/langfuse`, `infra/litellm` and `services/compose.yml` (our services). Each service builds from its own folder.
- Start order by healthchecks: datastores, then Langfuse and LiteLLM, then the MCP servers, then agent-service, then backend. One-shot jobs: `seaweedfs-init` (bucket, automatic), `ingest` and `seed-prompts` (profile `tools`).
- Variables: the root `.env` holds provider keys and app settings; each `infra/` folder owns its secrets in its own `.env` (template `.env.example` beside it). Each include reads only the `.env` files it needs, for interpolation, and each container gets only its own variables. Provider keys (Groq, OpenAI) live only in LiteLLM.
- Published ports: backend 8080, Langfuse 3000, LiteLLM 4000, SeaweedFS S3 8333 (browser media uploads), agent-service 9999 (dev), pgvector 5433 (dev). MCP servers, ClickHouse, Redis and platform-postgres are internal.
- Image pins: Langfuse `4`, LiteLLM `v1.113.2`, SeaweedFS `4.57`, ClickHouse `26.3.62.3`.

## Decisions and limits

- **One gateway for every hop** (LLM, embeddings, MCP, A2A): one place for keys, retries and fallbacks, spend and logs. Changing a model is a `config.yaml` edit. Cost: LiteLLM is a single point of failure and adds a hop.
- **Agent traces from the agent, gateway generations from LiteLLM:** the agent's LangChain callback builds the full tree. LiteLLM logs each upstream call with cost under the same Langfuse **session**, not inside the agent trace, so generations are not duplicated.
- **Prompts in Langfuse** (label `production`, 60 s client cache), with built-in defaults as fallback; Langfuse being down never fails a request.
- **SeaweedFS instead of MinIO** for Langfuse blob storage (MinIO's repo is archived; SeaweedFS is officially supported by Langfuse).
- **Tools behind MCP**: narrow tools, no raw SQL; the agent has no DB or Tavily credentials.
- **State is in memory** (`InMemorySaver`, `InMemoryTaskStore`): one agent-service replica; a restart clears conversations.
- **Auth only at the gateway**: LiteLLM keys guard models, MCP and A2A, but agent-service (9999 dev port) and the backend are unauthenticated.
- **Single-node platform**: the Langfuse compose setup has no HA or backups; production needs the Helm chart or managed ClickHouse and S3.
