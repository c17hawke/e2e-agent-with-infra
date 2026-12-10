# Setup

How to run the whole system (backend, agent service, two MCP servers, pgvector) on your machine. For the design see [HLD.md](HLD.md); for contracts see [specs.md](specs.md).

## Prerequisites

| Tool | Version used | Check with |
|---|---|---|
| Docker Desktop / Docker Engine with Compose | any recent version | `docker compose version` |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | 0.9+ (only to run tests or services outside Docker) | `uv --version` |
| Python | 3.13 (uv installs it if missing) | `uv python list` |

API keys:

- **Groq** (https://console.groq.com/keys): all chat models. The free tier works but is rate-limited.
- **Tavily** (https://app.tavily.com): web search. The free tier is enough.
- **OpenAI** (https://platform.openai.com/api-keys): embeddings only (`text-embedding-3-small`). No OpenAI chat model is called.

## 1. Configure environment variables

```bash
cp .env.example .env              # macOS / Linux / Git Bash
Copy-Item .env.example .env       # PowerShell
```

| Variable | Required | Used by | Description |
|---|---|---|---|
| `GROQ_API_KEY` | yes | agent-service | Groq API key |
| `GROQ_MODEL_01` | yes | agent-service | Orchestrator model (e.g. `openai/gpt-oss-120b`) |
| `GROQ_MODEL_02` | yes | agent-service | RAG and web sub-agent model (e.g. `openai/gpt-oss-20b`) |
| `TAVILY_API_KEY` | yes | web-search-mcp | Tavily API key |
| `OPENAI_API_KEY` | yes | knowledge-mcp, ingest | OpenAI key for embeddings |
| `BACKEND_PORT` | no | compose | Host port for the backend (default 8080) |
| `CORS_ORIGINS` | no | backend | Comma-separated browser origins allowed to call the backend |

`.env` is git-ignored, so never commit it. Compose gives each service only the variables it needs. `DATABASE_URL`, the MCP URLs and `A2A_PUBLIC_URL` are set by `docker-compose.yml`. They matter only if you run a service outside Docker (see the commented lines in `.env.example`).

## 2. Build and start everything

```bash
docker compose up -d --build
docker compose ps          # wait until every service shows "healthy"
```

Startup order follows healthchecks: pgvector, then both MCP servers, then agent-service, then backend. The pgvector image creates the `vector` extension on first start. Data persists in the `pgdata` volume.

| Service | URL |
|---|---|
| backend | http://localhost:8080 (`/chat`, `/chat/stream`, `/health`, `/docs`) |
| agent-service (dev) | http://localhost:9999 (`/.well-known/agent-card.json`, `/health`) |
| pgvector (dev) | `localhost:5433`, database `vectordb`, user and password `postgres` |

The MCP servers are reachable only inside the compose network. Host port 5433 (not 5432) avoids clashes with a native Postgres.

## 3. Load the knowledge base

```bash
docker compose run --rm ingest
```

This reads the fictional Nimbus Robotics documents in `services/knowledge-mcp/data/*.md`, splits them, embeds them with OpenAI `text-embedding-3-small` and stores them in the pgvector collection `nimbus_docs`. Expected output:

```
Ingested 22 chunks from 5 files: company_overview.md, engineering_handbook.md, faq.md, hr_policies.md, product_specs.md
```

Re-running recreates the collection. Run it again whenever you edit the data or change `EMBEDDING_MODEL`.

## 4. Try it

```bash
curl -X POST http://localhost:8080/chat -H "content-type: application/json" \
  -d '{"message": "Who is the CTO of Nimbus Robotics?"}'
# -> {"answer": "...", "conversation_id": "<id>"}   reuse the id to continue the conversation

curl -N -X POST http://localhost:8080/chat/stream -H "content-type: application/json" \
  -d '{"message": "What is the latest LangGraph release?"}'
# -> event: status ... event: answer ... event: done

curl http://localhost:9999/.well-known/agent-card.json      # the A2A agent card
```

| Question | Expected route |
|---|---|
| "How many PTO days can I carry over?" | knowledge-mcp |
| "What is the latest LangGraph release?" | web-search-mcp |
| "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA." | both |

## 5. Development (without Docker)

Each service is its own uv project. Run uv from inside the service folder:

```bash
cd services/agent-service && uv sync && uv run pytest     # offline tests, no keys needed
uv run ruff check . && uv run ruff format .                # config: ruff.toml at the repo root
```

To run a service from source, start pgvector with `docker compose up -d pgvector`, set the URL variables from `.env.example`, then `uv run knowledge-mcp`, `uv run web-search-mcp`, `uv run agent-service`, `uv run backend`. Set `MCP_PORT` so the two MCP servers use different ports. `uv run chat "question"` in `services/agent-service` talks to the agent directly, and `uv run backend-client "question"` in `services/backend` talks to it over A2A.

LangGraph Studio: from `services/agent-service`, `uvx --from "langgraph-cli[inmem]" langgraph dev` loads `langgraph.json` (`make_graph`, no checkpointer, the platform persists state).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `variable is not set` when running compose | `.env` is missing the named variable. Copy it from `.env.example`. |
| `ConfigError: Environment variable X is not set` | Same, when running outside Docker; or the value still holds the `<...>` placeholder. |
| Agent answers "could not find information" for a Nimbus question | Run `docker compose run --rm ingest`; the collection is empty. |
| `/chat` returns 502 | agent-service is down or unhealthy (`docker compose logs agent-service`), or the agent run failed (Groq or MCP error). |
| `/chat` returns 504 | The agent took longer than `AGENT_TIMEOUT_SECONDS` (default 120). |
| HTTP 429 from Groq | Free-tier rate limit. Wait a minute or use a smaller `GROQ_MODEL_01`. |
| OpenAI 401 during ingest or search | Set a valid `OPENAI_API_KEY` in `.env`. |
| Dimension mismatch after changing the embedding model | Re-run ingest to rebuild the collection. |
| `port is already allocated` for the backend | Another program uses the host port. Set `BACKEND_PORT` in `.env`. |
| `Connection refused` on port 5433 | Docker isn't running, or pgvector isn't started. |
| A client outside Docker can't follow the agent card | The card holds the in-network URL `http://agent-service:9999`. Set `A2A_PUBLIC_URL` to the address callers use. |

## Reset everything

```bash
docker compose down -v     # stops all services and deletes the pgdata volume
docker compose up -d --build && docker compose run --rm ingest
```
