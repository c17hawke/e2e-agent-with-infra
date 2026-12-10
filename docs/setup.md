# Setup

How to get the orchestrator, the RAG agent and the web agent running on your machine.

## Prerequisites

| Tool | Version used | Check with |
|---|---|---|
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | 0.9+ | `uv --version` |
| Python | 3.13 (uv installs it if it's missing) | `uv python list` |
| Docker Desktop / Docker Engine with Compose | any recent version | `docker compose version` |

You also need two API keys:

- **OpenRouter** (https://openrouter.ai/keys). Every chat model and the embedding model go through it, so the account needs credit.
- **Tavily** (https://app.tavily.com). The web agent uses it for search; the free tier is enough.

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
| `OPENROUTER_API_KEY` | yes | OpenRouter API key |
| `OPENROUTER_MODEL_01` | yes | Model for the orchestrator |
| `OPENROUTER_MODEL_02` | yes | Model for the RAG and web sub-agents |
| `OPENROUTER_EMB_MODEL` | yes | Embedding model (default `sentence-transformers/paraphrase-minilm-l6-v2`, 384 dimensions) |
| `TAVILY_API_KEY` | yes | Tavily API key |
| `DATABASE_URL` | no | psycopg3 SQLAlchemy URL. Defaults to `postgresql+psycopg://postgres:postgres@localhost:5432/vectordb`, which matches `docker-compose.yml` |

`.env` is git-ignored, so never commit it. Variables already set in your shell take precedence over values in `.env`.

## 3. Start Postgres with pgvector

```bash
docker compose up -d
docker compose ps          # wait until the status shows "healthy"
```

This runs the `pgvector/pgvector:pg17` image as the container `e2e-agent-pgvector`:

- Port: `5432`
- Database: `vectordb`
- User and password: `postgres` / `postgres`

Data persists in the `pgdata` Docker volume. You don't need to run any SQL by hand, because the app creates the `vector` extension and its tables on first use.

If port 5432 is already taken on your machine:

1. Change the host side of the port mapping in `docker-compose.yml`, for example to `"5433:5432"`.
2. Set `DATABASE_URL` in `.env` to use the same port.

## 4. Load the knowledge base

```bash
uv run ingest
```

This reads the made-up Nimbus Robotics documents in `data/*.md` and splits them into chunks. It then embeds the chunks through OpenRouter and stores them in the pgvector collection `nimbus_docs`. Expected output:

```
Ingested N chunks from 5 files: company_overview.md, engineering_handbook.md, faq.md, hr_policies.md, product_specs.md
```

Re-running ingest drops and recreates the collection. Run it again whenever you edit `data/` or change `OPENROUTER_EMB_MODEL`.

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

## 6. Verify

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
| `Connection refused` on port 5432 | Docker isn't running, or you haven't run `docker compose up -d`. On Windows, start Docker Desktop first. |
| HTTP 402 from OpenRouter | The OpenRouter account is out of credit; add credit. Chat calls are already capped at `max_tokens=2048` in `src/e2e_agent/llm.py`. |
| Dimension mismatch errors after changing the embedding model | Run `uv run ingest` again to rebuild the collection. |
| The answer says "could not find information" for a Nimbus question | Check that ingest succeeded and the row count is above 0. |

## Reset everything

```bash
docker compose down -v     # stops Postgres and deletes the pgdata volume
uv run ingest              # after `docker compose up -d`, reload the data
```
