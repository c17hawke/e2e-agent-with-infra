# CLAUDE.md

A multi-agent system: an orchestrator (LangChain `create_agent`) routes questions to a RAG agent (LangGraph `StateGraph` over pgvector) and to a web-search agent (`create_agent` + Tavily). The chat models run on Groq (`langchain-groq`). Embeddings come from OpenAI `text-embedding-3-small` (`langchain-openai`, 1536 dimensions); nothing runs locally, so the image stays small.

## Hard rules

- **Never read, open, print, cat, grep or edit `.env`.** To learn which variables exist, read `.env.example`. If you add a new variable, add it to `.env.example` with a placeholder and tell the user to set it in `.env` themselves.
- **Use uv only.** Use `uv add` / `uv remove` / `uv sync` / `uv run`. Never use `pip`, and never edit dependency lists in `pyproject.toml` by hand.
- Use the current LangGraph / LangChain 1.x APIs:
  - `langchain.agents.create_agent`, not the deprecated `langgraph.prebuilt.create_react_agent`
  - `langgraph.checkpoint.memory.InMemorySaver`
  - `langchain_postgres.PGVector`
- Treat `message.text` as a property, not a method.

## Commands

The full setup guide is in `docs/setup.md`; keep it in step when you change setup steps, env vars or infra. After a major infra, architecture or flow change, use the `update-hld` skill (`.claude/skills/update-hld`) to update `docs/HLD.md`, `docs/reference.md` and the README.

```bash
uv sync                      # install
docker compose up -d         # Postgres 17 + pgvector on host port 5433 (5432 is often taken by a native Postgres)
uv run ingest                # (re)load data/*.md into pgvector collection "nimbus_docs"
uv run chat ["question"]     # orchestrator REPL / one-shot
uv run agent-service         # A2A server on :9999 (agent card at /.well-known/agent-card.json)
uv run a2a-client "question"  # call the A2A server
docker compose up -d --build # Postgres + agent-service container
uv run pytest                # offline tests: fake models, no keys / DB / network
uv run ruff check . && uv run ruff format .
```

## Architecture

| File | Role |
|---|---|
| `src/e2e_agent/config.py` | `get_settings()` (cached) reads env vars; `load_dotenv` runs at import time. Constants: `COLLECTION_NAME`, `DATA_DIR`, `EMBEDDING_MODEL`. |
| `src/e2e_agent/llm.py` | `get_chat_model("orchestrator" \| "worker")` returns a `ChatGroq` using `GROQ_MODEL_01` / `GROQ_MODEL_02`, with `max_tokens=2048`. `get_embeddings()` returns an `OpenAIEmbeddings` (`OPENAI_API_KEY`); it's `lru_cache`d so one client is built per process. `message_text()` strips `<think>` blocks. |
| `src/e2e_agent/vectorstore.py` | `get_vectorstore()` → `PGVector` |
| `src/e2e_agent/ingest.py` | Markdown header split, then a recursive split (800/100). Sets the `source` metadata to the file name and uses deterministic ids. |
| `src/e2e_agent/agents/rag_agent.py` | `build_rag_graph(model=, retriever=)`: rewrite_query → retrieve → grade_documents → generate \| not_found. Input `{"question"}`, output adds `answer` and `sources`. |
| `src/e2e_agent/agents/web_agent.py` | `build_web_agent(model=, tools=)`: `create_agent` + `TavilySearch` |
| `src/e2e_agent/agents/orchestrator.py` | `build_orchestrator(...)` wraps the sub-agents as the `ask_knowledge_base` / `search_web` tools and has an `InMemorySaver`. `make_graph()` is the entry point for `langgraph.json` and has no checkpointer. |
| `src/e2e_agent/a2a/` | `executor.py`: `OrchestratorExecutor(agent)` maps A2A `context_id` to the LangGraph `thread_id` and emits Task, WORKING, artifact, COMPLETED events. `server.py`: `build_app(agent=, public_url=)` builds the card and JSON-RPC routes (a2a-sdk 1.x route factories). `client.py`: `ask()` / `a2a-client`. |
| `src/e2e_agent/cli.py` | Streams `stream_mode="updates"` and prints tool calls |

## Conventions

- Every builder accepts injected `model` / `retriever` / `tools` / sub-graphs. Tests use this with `FakeMessagesListChatModel` (sub-classed with a no-op `bind_tools` for `create_agent`). Keep new agents injectable the same way.
- If you change `EMBEDDING_MODEL`, re-run `uv run ingest`: stored vectors from another model can't be compared with new ones.
- Network clients (Groq, Postgres, Tavily) and the embeddings client are created only when a builder runs with no injected dependency, so importing modules stays side-effect free apart from `load_dotenv`.
- The knowledge-base content in `data/` is fictional. After you change it, re-run `uv run ingest`.
- Ruff settings: line length 100, rules E, F, I, UP, B.
