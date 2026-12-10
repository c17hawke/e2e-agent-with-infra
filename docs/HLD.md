# High-level design

Short, current-state view of the system. Details: `specs.md` (contracts), `setup.md` (running it), `risk.md`, `reference.md` (sources).

## System context

```mermaid
flowchart LR
    FE[Frontend / curl] -- "HTTP + SSE" --> BE["backend<br/>FastAPI :8080 (host)"]
    EXT[Other A2A agents] -. A2A .-> AG
    BE -- "A2A JSON-RPC + SSE" --> AG
    subgraph AG["agent-service :9999"]
        direction TB
        EX["A2A executor<br/>contextId = thread_id"] --> O["Orchestrator<br/>create_agent + InMemorySaver"]
        O -- ask_knowledge_base --> R["RAG agent<br/>StateGraph"]
        O -- search_web --> W["Web agent<br/>create_agent"]
    end
    R -- "MCP: search_knowledge_base" --> KM["knowledge-mcp<br/>FastMCP :8000"]
    W -- "MCP: web_search" --> WM["web-search-mcp<br/>FastMCP :8000"]
    KM <--> PG[("pgvector<br/>:5432")]
    KM -. embeddings .-> OA[OpenAI<br/>text-embedding-3-small]
    WM --> TV[Tavily]
    O --> GQ[Groq]
    R --> GQ
    W --> GQ
    ING["ingest job<br/>(run once)"] --> KM
    ING --> PG
```

The ingest job uses the knowledge-mcp image (it owns `data/` and the embeddings code).

## Services

| Service | Folder | Role |
|---|---|---|
| backend | `services/backend` | Chat API (`/chat`, `/chat/stream`). Speaks A2A to the agent; never imports LangGraph |
| agent-service | `services/agent-service` | Orchestrator, RAG graph and web agent, served over A2A. Holds only the Groq key |
| knowledge-mcp | `services/knowledge-mcp` | `search_knowledge_base` tool, embeddings, pgvector access, ingest |
| web-search-mcp | `services/web-search-mcp` | `web_search` tool over Tavily |
| pgvector | `services/pgvector` | Postgres 17 with the `vector` extension |

## Request flow

```mermaid
sequenceDiagram
    participant C as Client
    participant B as backend
    participant A as agent-service
    participant M as MCP server
    C->>B: POST /chat/stream {message, conversation_id}
    B->>A: A2A SendStreamingMessage (contextId)
    A-->>B: Task, WORKING "Thinking..."
    A->>M: call tool (search_knowledge_base / web_search)
    A-->>B: WORKING "Calling <tool>"
    M-->>A: chunks or results
    A-->>B: artifact "answer", COMPLETED
    B-->>C: SSE status, answer, done
```

## Deployment

- One root `docker-compose.yml`; each service builds from its own folder and has its own `pyproject.toml`, `uv.lock` and Dockerfile.
- Start order by healthchecks: pgvector, then knowledge-mcp and web-search-mcp, then agent-service, then backend.
- Each service gets only its own variables from the root `.env` (least privilege).
- Published ports: backend 8080 (container 8000), agent-service 9999 (dev), pgvector 5433 (dev). MCP servers are internal.
- Ingest: `docker compose run --rm ingest` (profile `tools`).

## Decisions and limits

- **Tools behind MCP**: the agent has no DB, OpenAI or Tavily credentials, and tools are narrow (no raw SQL).
- **A2A for backend to agent**: open standard with streaming. A plain REST wrapper would be simpler for one private caller.
- **Ingest as a run-once container**, not Airflow.
- **State is in memory** (`InMemorySaver`, `InMemoryTaskStore`): one agent-service replica, and a restart clears conversations.
- **No authentication** on any service: keep MCP and agent on the private network until auth is added.
- Fictional corpus in `services/knowledge-mcp/data/`; changing it or `EMBEDDING_MODEL` requires re-running ingest.
