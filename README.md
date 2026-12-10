# e2e-agent-with-infra

A multi-agent system built with **LangGraph 1.x** and **LangChain 1.x**:

- **Orchestrator agent**: decides which specialist to call and writes the final answer.
- **RAG agent**: an explicit LangGraph `StateGraph` that searches a **pgvector** (Postgres) knowledge base about *Nimbus Robotics*, a made-up company.
- **Web agent**: a LangChain `create_agent` with the **Tavily** web-search tool.

Chat models run on **Groq**. Embeddings come from **OpenAI** `text-embedding-3-small` (1536 dimensions, API call, nothing local). **uv** manages the project.

## Architecture

```mermaid
flowchart LR
    U[User] --> O["Orchestrator<br/>create_agent · GROQ_MODEL_01"]
    O -- ask_knowledge_base --> R
    O -- search_web --> W
    subgraph R["RAG agent (StateGraph) · MODEL_02"]
        direction LR
        RW[rewrite_query] --> RT[retrieve] --> G[grade_documents]
        G -->|relevant docs| GEN[generate]
        G -->|none| NF[not_found]
    end
    RT <--> PG[(Postgres + pgvector)]
    RT -. embed query .-> E[OpenAI<br/>text-embedding-3-small]
    subgraph W["Web agent (create_agent) · MODEL_02"]
        T[tavily_search]
    end
```

- The orchestrator uses the **sub-agents-as-tools** pattern. Each sub-agent is a compiled graph wrapped in a `@tool`.
- An `InMemorySaver` checkpointer gives the orchestrator multi-turn memory per `thread_id`.
- The RAG agent rewrites the question into a search query and retrieves the top 4 chunks. It then asks the LLM to grade each chunk for relevance. It answers only from the chunks that pass, citing source files; if none pass, it says it could not find the answer.

The agent can also run as an A2A service in its own container. See **[docs/HLD.md](docs/HLD.md)** for the system diagram and request flow, and **[docs/reference.md](docs/reference.md)** for sources.

## Project layout

```
docker-compose.yml        pgvector/pgvector:pg17 on localhost:5433 + the agent-service container
Dockerfile                image for the A2A agent service
data/*.md                 fictional Nimbus Robotics corpus (ingested into pgvector)
docs/                     setup.md, HLD.md (design), reference.md (sources)
langgraph.json            LangGraph Studio / `langgraph dev` entry point
src/e2e_agent/
  config.py               env-var settings (reads .env)
  llm.py                  Groq chat model + OpenAI embeddings
  vectorstore.py          PGVector store (collection: nimbus_docs)
  ingest.py               chunk + embed + load data/ into pgvector
  agents/rag_agent.py     RAG StateGraph
  agents/web_agent.py     Tavily web-search agent
  agents/orchestrator.py  orchestrator agent
  cli.py                  interactive chat
  a2a/executor.py         A2A AgentExecutor wrapping the orchestrator
  a2a/server.py           A2A agent service (agent card + JSON-RPC, `uv run agent-service`)
  a2a/client.py           A2A client (`uv run a2a-client "question"`)
tests/                    offline tests with fake models (no keys / DB needed)
```

## Setup

> For the full guide (prerequisites, environment variables, database checks and troubleshooting), see **[docs/setup.md](docs/setup.md)**.

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker, a Groq API key and a Tavily API key.

```bash
# 1. Install dependencies
uv sync

# 2. Configure environment
cp .env.example .env        # then fill in your keys

# 3. Start Postgres + pgvector
docker compose up -d

# 4. Load the made-up knowledge base into pgvector
uv run ingest
```

### Environment variables

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Groq key, used for every chat call |
| `GROQ_MODEL_01` | Orchestrator model (e.g. `openai/gpt-oss-120b`) |
| `GROQ_MODEL_02` | Sub-agent model for RAG + web (e.g. `openai/gpt-oss-20b`) |
| `TAVILY_API_KEY` | Tavily web search |
| `DATABASE_URL` | SQLAlchemy/psycopg3 URL; defaults to the docker-compose database on port 5433 |

`OPENAI_API_KEY` is used only for embeddings. The model is set by `EMBEDDING_MODEL` in `src/e2e_agent/config.py`.

## Usage

```bash
uv run chat                                   # interactive REPL
uv run chat "What is the PTO policy at Nimbus Robotics?"   # one-shot
```

The CLI prints each routing decision as it happens:

```
You: How long does the Nimbus Scout S2 fly, and how does that compare to the DJI Mavic 3?
  -> ask_knowledge_base('What is the flight time of the Nimbus Scout S2?')
  -> search_web('DJI Mavic 3 flight time')
  <- ask_knowledge_base returned 212 chars
  <- search_web returned 640 chars
Assistant: ...
```

Example questions:

- Knowledge base: "Who is the CTO?", "How many PTO days can I carry over?", "What is the firmware release process?"
- Web: "What's the latest LangGraph release?"
- Both: "Compare Nimbus Cloud's uptime SLA with AWS's EC2 SLA."

### A2A agent service

The orchestrator can run as an [A2A](https://a2a-protocol.org) service, in a container next to Postgres:

```bash
docker compose up -d --build
docker compose run --rm agent-service python -m e2e_agent.ingest   # first time only
```

| What | URL |
|---|---|
| Agent card | http://localhost:9999/.well-known/agent-card.json |
| JSON-RPC endpoint | http://localhost:9999/a2a/jsonrpc/ |
| Health check | http://localhost:9999/health |

Try it with the bundled client (calls that share a `--context` id share memory):

```bash
uv run a2a-client "Who is the CTO of Nimbus Robotics?"
```

The service keeps conversations in memory and has no authentication, so run one replica on a private network. See [docs/setup.md](docs/setup.md) for details and [docs/HLD.md](docs/HLD.md) for the design.

### LangGraph Studio (optional)

```bash
uvx --from "langgraph-cli[inmem]" langgraph dev
```

This loads the `orchestrator` graph from `langgraph.json` (`make_graph`, without the in-memory checkpointer, because the platform provides persistence).

## Development

```bash
uv run pytest           # offline tests (fake LLMs / retriever)
uv run ruff check .     # lint
uv run ruff format .    # format
uv add <package>        # add a dependency (never pip)
```

To change the knowledge base, edit or add Markdown files in `data/` and re-run `uv run ingest`. Each ingest recreates the collection.

## Troubleshooting

- **`password authentication failed for user "postgres"`**: another Postgres (often a native Windows install) owns port 5432. The container is published on **5433** for this reason; make sure `DATABASE_URL` in `.env` uses 5433.
- **Connection refused on 5433**: Docker isn't running, or `docker compose up -d` hasn't been run yet.
- **HTTP 429 from Groq**: you've hit the free-tier rate limit. Wait a minute or use a smaller model.
- **Changing the embedding model**: vectors from different models aren't comparable, so re-run `uv run ingest`. Ingest drops and recreates the collection.
