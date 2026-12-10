# e2e-agent-with-infra

A multi-service agent system built with **LangGraph 1.x**, **LangChain 1.x**, **A2A** and **MCP**. Each service has its own folder, dependencies and Docker image; one root `docker-compose.yml` runs them all.

| Service | What it does |
|---|---|
| [`services/backend`](services/backend) | FastAPI chat API (`/chat`, `/chat/stream` SSE). Talks to the agent over A2A. |
| [`services/agent-service`](services/agent-service) | Orchestrator, RAG graph and web agent on Groq, served over **A2A**. |
| [`services/knowledge-mcp`](services/knowledge-mcp) | FastMCP server over pgvector (OpenAI `text-embedding-3-small`), plus the ingest job and the fictional *Nimbus Robotics* corpus. |
| [`services/web-search-mcp`](services/web-search-mcp) | FastMCP server over Tavily web search. |
| [`services/pgvector`](services/pgvector) | Postgres 17 with the `vector` extension. |

```mermaid
flowchart LR
    C[Client] --> B[backend]
    B -- A2A --> A[agent-service]
    A -- MCP --> K[knowledge-mcp] --> P[(pgvector)]
    A -- MCP --> W[web-search-mcp] --> T[Tavily]
```

Design: [docs/HLD.md](docs/HLD.md) · Contracts: [docs/specs.md](docs/specs.md) · Risks: [docs/risk.md](docs/risk.md) · Sources: [docs/reference.md](docs/reference.md)

## Quick start

> Full guide with prerequisites, environment variables and troubleshooting: **[docs/setup.md](docs/setup.md)**.

```bash
cp .env.example .env                    # then fill in GROQ, TAVILY and OPENAI keys
docker compose up -d --build            # wait until `docker compose ps` shows everything healthy
docker compose run --rm ingest          # load the knowledge base (first time, or after editing data)

curl -X POST http://localhost:8080/chat -H "content-type: application/json" \
  -d '{"message": "Who is the CTO of Nimbus Robotics?"}'
```

Example questions: "How many PTO days can I carry over?" (knowledge base), "What's the latest LangGraph release?" (web), "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA." (both).

| What | URL |
|---|---|
| Chat API | http://localhost:8080 (`/chat`, `/chat/stream`, `/docs`) |
| A2A agent card | http://localhost:9999/.well-known/agent-card.json |
| A2A JSON-RPC endpoint | http://localhost:9999/a2a/jsonrpc/ |

Pass the returned `conversation_id` back to continue a conversation. The services keep conversations in memory and have no authentication, so run one agent-service replica on a private network (see [docs/risk.md](docs/risk.md)).

## Development

Each service is its own [uv](https://docs.astral.sh/uv/) project:

```bash
cd services/<name>
uv sync
uv run pytest                           # offline tests with fakes: no keys, database or network
uv run ruff check . && uv run ruff format .
```

Rules for contributors and for Claude Code are in [CLAUDE.md](CLAUDE.md).
