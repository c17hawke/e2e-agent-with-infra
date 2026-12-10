# e2e-agent-with-infra

A multi-agent system built with **LangGraph 1.x** and **LangChain 1.x**:

- **Orchestrator agent**: decides which specialist to call and writes the final answer.
- **RAG agent**: an explicit LangGraph `StateGraph` that searches a **pgvector** (Postgres) knowledge base about *Nimbus Robotics*, a made-up company.
- **Web agent**: a LangChain `create_agent` with the **Tavily** web-search tool.

All models are served through **OpenRouter**. **uv** manages the project.

## Architecture

```mermaid
flowchart LR
    U[User] --> O["Orchestrator<br/>create_agent · OPENROUTER_MODEL_01"]
    O -- ask_knowledge_base --> R
    O -- search_web --> W
    subgraph R["RAG agent (StateGraph) · MODEL_02"]
        direction LR
        RW[rewrite_query] --> RT[retrieve] --> G[grade_documents]
        G -->|relevant docs| GEN[generate]
        G -->|none| NF[not_found]
    end
    RT <--> PG[(Postgres + pgvector)]
    subgraph W["Web agent (create_agent) · MODEL_02"]
        T[tavily_search]
    end
```

- The orchestrator uses the **sub-agents-as-tools** pattern. Each sub-agent is a compiled graph wrapped in a `@tool`.
- An `InMemorySaver` checkpointer gives the orchestrator multi-turn memory per `thread_id`.
- The RAG agent rewrites the question into a search query and retrieves the top 4 chunks. It then asks the LLM to grade each chunk for relevance. It answers only from the chunks that pass, citing source files; if none pass, it says it could not find the answer.

## Project layout

```
docker-compose.yml        pgvector/pgvector:pg17 on localhost:5432
data/*.md                 fictional Nimbus Robotics corpus (ingested into pgvector)
langgraph.json            LangGraph Studio / `langgraph dev` entry point
src/e2e_agent/
  config.py               env-var settings (reads .env)
  llm.py                  OpenRouter chat model + embeddings factories
  vectorstore.py          PGVector store (collection: nimbus_docs)
  ingest.py               chunk + embed + load data/ into pgvector
  agents/rag_agent.py     RAG StateGraph
  agents/web_agent.py     Tavily web-search agent
  agents/orchestrator.py  orchestrator agent
  cli.py                  interactive chat
tests/test_smoke.py       offline tests with fake models (no keys / DB needed)
```

## Setup

> For the full guide (prerequisites, environment variables, database checks and troubleshooting), see **[docs/setup.md](docs/setup.md)**.

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker, an OpenRouter API key and a Tavily API key.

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
| `OPENROUTER_API_KEY` | OpenRouter key, used for every chat and embedding call |
| `OPENROUTER_MODEL_01` | Orchestrator model |
| `OPENROUTER_MODEL_02` | Sub-agent model (RAG + web) |
| `OPENROUTER_EMB_MODEL` | Embedding model (`paraphrase-minilm-l6-v2` → 384-dim vectors) |
| `TAVILY_API_KEY` | Tavily web search |
| `DATABASE_URL` | SQLAlchemy/psycopg3 URL; defaults to the docker-compose database |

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

- **HTTP 402 from OpenRouter**: the account is out of credit. Chat models are capped at `max_tokens=2048` (see `llm.py`) so that OpenRouter doesn't reserve a model's full output window. If the 402 persists, add credits.
- **Connection refused on 5432**: Docker isn't running, or `docker compose up -d` hasn't been run yet.
- **Changing the embedding model**: the vector dimension changes with the model, so re-run `uv run ingest`. Ingest drops and recreates the collection.
