# Setup

How to get the orchestrator, the RAG agent and the web agent running on your machine.

## Prerequisites

| Tool | Version used | Check with |
|---|---|---|
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | 0.9+ | `uv --version` |
| Python | 3.13 (uv installs it if it's missing) | `uv python list` |
| Docker Desktop / Docker Engine with Compose | any recent version | `docker compose version` |

You also need three API keys:

- **Groq** (https://console.groq.com/keys). All chat models run on it; the free tier works but is rate-limited.
- **Tavily** (https://app.tavily.com). The web agent uses it for search; the free tier is enough.

- **OpenAI** (https://platform.openai.com/api-keys). Used only for embeddings (`text-embedding-3-small`); no OpenAI chat model is called.

## 1. Install dependencies

From the project root:

```bash
uv sync
```

This creates `.venv/` and installs the exact versions pinned in `uv.lock`, including the dev tools (pytest, ruff). Always use uv, never pip:

```bash
uv add <package>          # runtime dependency
uv add --dev <package>    # dev-only dependency
```

## 2. Configure environment variables

Copy the template and fill in your keys:

```bash
cp .env.example .env              # macOS / Linux / Git Bash
Copy-Item .env.example .env       # PowerShell
```

| Variable | Required | Description |
|---|---|---|
| `GROQ_API_KEY` | yes | Groq API key |
| `GROQ_MODEL_01` | yes | Model for the orchestrator (e.g. `openai/gpt-oss-120b`) |
| `GROQ_MODEL_02` | yes | Model for the RAG and web sub-agents (e.g. `openai/gpt-oss-20b`) |
| `TAVILY_API_KEY` | yes | Tavily API key |
| `OPENAI_API_KEY` | yes | OpenAI key, used only for `text-embedding-3-small` embeddings |
| `A2A_PUBLIC_URL` | no | URL other services use to reach the agent service. It is written into the agent card. Defaults to `http://localhost:9999` |
| `DATABASE_URL` | no | psycopg3 SQLAlchemy URL. Defaults to `postgresql+psycopg://postgres:postgres@localhost:5433/vectordb`, which matches `docker-compose.yml` |

The embedding model name isn't an environment variable. To change it, edit `EMBEDDING_MODEL` in `src/e2e_agent/config.py` and re-run ingest.

`.env` is git-ignored, so never commit it. Variables already set in your shell take precedence over values in `.env`.

## 3. Start Postgres with pgvector

```bash
docker compose up -d
docker compose ps          # wait until the status shows "healthy"
```

This runs the `pgvector/pgvector:pg17` image as the container `e2e-agent-pgvector`:

- Host port: `5433` (the container's own port is 5432)
- Database: `vectordb`
- User and password: `postgres` / `postgres`

Data persists in the `pgdata` Docker volume. You don't need to run any SQL by hand, because the app creates the `vector` extension and its tables on first use.

The host port is 5433, not the usual 5432, because a natively installed Postgres often already listens on 5432. When that happens, connections reach the native server and fail with `password authentication failed`. If 5433 is also taken, change the host side of the mapping in `docker-compose.yml` and set the same port in `DATABASE_URL`.

## 4. Load the knowledge base

```bash
uv run ingest
```

This reads the made-up Nimbus Robotics documents in `data/*.md` and splits them into chunks. It then embeds the chunks with OpenAI `text-embedding-3-small` and stores them in the pgvector collection `nimbus_docs`. Expected output:

```
Collection not found          # first run only: there's no old collection to delete
Ingested 22 chunks from 5 files: company_overview.md, engineering_handbook.md, faq.md, hr_policies.md, product_specs.md
```

Re-running ingest drops and recreates the collection. Run it again whenever you edit `data/` or change `EMBEDDING_MODEL`.

To check the rows in the database:

```bash
docker exec -it e2e-agent-pgvector psql -U postgres -d vectordb -c "SELECT count(*) FROM langchain_pg_embedding;"
```

## 5. Run

```bash
uv run chat                                    # interactive chat; type 'exit' to quit
uv run chat "Who is the CTO of Nimbus Robotics?"  # ask one question and exit
```

Optionally, you can run the orchestrator in LangGraph Studio:

```bash
uvx --from "langgraph-cli[inmem]" langgraph dev
```

## 6. Run as an A2A agent service

The orchestrator can also run as a service that speaks the [A2A protocol](https://a2a-protocol.org) (JSON-RPC over HTTP, with SSE streaming). A backend such as a FastAPI app can call it without importing LangGraph.

```bash
uv run agent-service                       # on the host: http://localhost:9999
# or in a container, next to Postgres:
docker compose up -d --build              # builds the image and starts agent-service
docker compose run --rm agent-service python -m e2e_agent.ingest   # load data/ (use the in-network DB)
```

In the container, `DATABASE_URL` is overridden to `pgvector:5432`, so ingest must run inside the compose network when you use the containerised service. If you already ran `uv run ingest` on the host against the same database, you don't need to repeat it.

Check it:

```bash
curl http://localhost:9999/health
curl http://localhost:9999/.well-known/agent-card.json
uv run a2a-client "Who is the CTO of Nimbus Robotics?"     # prints progress, then the answer
uv run a2a-client "And where were they hired from?" --context <same id>   # shares memory
```

Calls that share a `contextId` share conversation memory. Memory and task state are held in process, so run a single replica, and a restart clears them. The service has no authentication: keep it on the private Docker network, or put an auth layer in front before you expose it.

## 7. Verify

```bash
uv run pytest          # offline tests; need no keys, database or network
uv run ruff check .    # lint
```

To check routing end to end, try these questions:

| Question | Expected route |
|---|---|
| "How many PTO days can I carry over?" | `ask_knowledge_base` |
| "What is the latest LangGraph release?" | `search_web` |
| "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA." | both |

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ConfigError: Environment variable X is not set` | `.env` is missing the variable, or it still holds the `<...>` placeholder. |
| `password authentication failed for user "postgres"` | Another Postgres owns the port you're connecting to. Check that `DATABASE_URL` in `.env` uses 5433, the container's host port. |
| `Connection refused` on port 5433 | Docker isn't running, or you haven't run `docker compose up -d`. On Windows, start Docker Desktop first. |
| HTTP 429 from Groq | You've hit the free-tier rate limit. Wait a minute, or set `GROQ_MODEL_01` to a smaller model. |
| `ConfigError: ... OPENAI_API_KEY` or an OpenAI 401 | Set a valid `OPENAI_API_KEY` in `.env`. |
| Agent card shows the wrong URL, or a client can't reach the service | Set `A2A_PUBLIC_URL` to the address the *caller* uses (e.g. `http://agent-service:9999` from another container). |
| `agent-service` container can't connect to Postgres | Inside Compose the host is `pgvector:5432`, not `localhost:5433`. Compose sets this for you; don't override `DATABASE_URL` for it. |
| Dimension mismatch errors after changing the embedding model (an old collection holds 384-dim vectors) | Run `uv run ingest` again to rebuild the collection. |
| The answer says "could not find information" for a Nimbus question | Check that ingest succeeded and the row count is above 0. |

## Reset everything

```bash
docker compose down -v     # stops Postgres and deletes the pgdata volume
uv run ingest              # after `docker compose up -d`, reload the data
```
