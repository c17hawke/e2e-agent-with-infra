# High-level design

Short, current-state view of the system. Details live in `docs/setup.md` and the code; sources are in `docs/reference.md`.

## System context

```mermaid
flowchart LR
    FE[Frontend] --> BE["FastAPI backend<br/>(planned, A2A client)"]
    BE -- "A2A JSON-RPC + SSE" --> AS
    EXT[Other A2A agents / clients] -- A2A --> AS
    CLI["uv run chat"] --> O
    subgraph AS["agent-service container :9999"]
        direction TB
        EX["OrchestratorExecutor<br/>context_id = thread_id"] --> O["Orchestrator<br/>create_agent + InMemorySaver"]
        O -- ask_knowledge_base --> R["RAG agent<br/>StateGraph"]
        O -- search_web --> W["Web agent<br/>create_agent"]
    end
    R <--> PG[("pgvector container<br/>:5432 (host :5433)")]
    R -. embeddings .-> EM["OpenAI<br/>text-embedding-3-small"]
    O --> GQ[Groq]
    R --> GQ
    W --> GQ
    W --> TV[Tavily]
```

The backend box is not built yet. Everything else exists.

## Components

| Component | Where | Role |
|---|---|---|
| Orchestrator | `agents/orchestrator.py` | Routes a question to the RAG or web sub-agent, writes the final answer, keeps per-thread memory |
| RAG agent | `agents/rag_agent.py` | rewrite_query, retrieve, grade_documents, then generate or not_found |
| Web agent | `agents/web_agent.py` | Tavily search through `create_agent` |
| A2A executor | `a2a/executor.py` | One A2A request = one orchestrator run. Emits Task, WORKING (per tool call), answer artifact, COMPLETED or FAILED |
| A2A server | `a2a/server.py` | Agent card at `/.well-known/agent-card.json`, JSON-RPC at `/a2a/jsonrpc/`, `/health` |
| A2A client | `a2a/client.py` | `uv run a2a-client`; template for the backend |
| Ingest | `ingest.py` | `data/*.md` into the pgvector collection `nimbus_docs` |

## Request flow (A2A)

```mermaid
sequenceDiagram
    participant C as Client / backend
    participant S as agent-service
    participant O as Orchestrator
    participant T as Sub-agent (RAG or web)
    C->>S: GET /.well-known/agent-card.json
    C->>S: SendStreamingMessage (contextId)
    S-->>C: Task, WORKING "Thinking..."
    S->>O: astream(thread_id = contextId)
    O->>T: tool call
    S-->>C: WORKING "Calling <tool>"
    T-->>O: answer + sources
    O-->>S: final message
    S-->>C: artifact "answer", COMPLETED
```

## Deployment

- `docker compose up -d --build` starts `pgvector` (healthcheck) and `agent-service` (waits for it).
- Config comes from `.env` through `env_file`. Compose overrides `DATABASE_URL` to `pgvector:5432` and sets `A2A_PUBLIC_URL`.
- Ports: `9999` (agent service), `5433` on the host for Postgres.

## Decisions and limits

- **A2A for backend to agent.** It is an open standard for agent interop. For one private backend, a plain REST/SSE wrapper would be simpler (see reference.md).
- **State is in memory** (`InMemorySaver`, `InMemoryTaskStore`): one replica only, and a restart clears conversations.
- **No authentication** on the service: keep it on the private network until a bearer-token check is added.
- **Small image**: embeddings are an OpenAI API call, so there is no PyTorch or local model in the image. Each ingest and each RAG query makes an embeddings call (needs `OPENAI_API_KEY`, adds a little latency and cost).
- Fictional corpus in `data/`; changing it or `EMBEDDING_MODEL` requires re-running ingest.
