# CLAUDE.md

A multi-service agent system. A FastAPI **backend** calls an **agent-service** over A2A. The agent service runs an orchestrator (LangChain `create_agent`) that routes questions to a RAG agent (LangGraph `StateGraph`) and a web-search agent (`create_agent`). Both get their data through MCP servers: **knowledge-mcp** (FastMCP over pgvector, OpenAI `text-embedding-3-small`) and **web-search-mcp** (FastMCP over Tavily). Chat models run on Groq (`langchain-groq`). Each service lives in its own folder under `services/`.

## Hard rules

- **Never read, open, print, cat, grep or edit `.env`.** To learn which variables exist, read `.env.example`. If you add a new variable, add it to `.env.example` with a placeholder and tell the user to set it in `.env` themselves.
- **Use uv only.** Use `uv add` / `uv remove` / `uv sync` / `uv run`. Never use `pip`, and never edit dependency lists in a `pyproject.toml` by hand.
- **One project per service.** Each folder under `services/` has its own `pyproject.toml`, `uv.lock`, `Dockerfile` and tests. Run uv from inside the service folder (or `uv run --project services/<name> ...`). Services talk only over the network (A2A, MCP, SQL), never by importing each other.
- The **backend must not import LangGraph or LangChain**; it only speaks A2A to the agent service.
- Use the current LangGraph / LangChain 1.x APIs:
  - `langchain.agents.create_agent`, not the deprecated `langgraph.prebuilt.create_react_agent`
  - `langgraph.checkpoint.memory.InMemorySaver`
  - `langchain_postgres.PGVector`
- Treat `message.text` as a property, not a method.
- **Keep the docs in step.** After a spec or design change, update `docs/specs.md` in the same task, and `docs/risk.md` if a risk changed. After a major infra, architecture or flow change, use the `update-hld` skill (`.claude/skills/update-hld`). `docs/setup.md` must follow setup steps, env vars and infra.

## Commands

The full setup guide is in `docs/setup.md`.

```bash
docker compose up -d --build            # pgvector, knowledge-mcp, web-search-mcp, agent-service, backend
docker compose run --rm ingest          # (re)load knowledge-mcp/data/*.md into pgvector "nimbus_docs"
curl -X POST localhost:8080/chat -H 'content-type: application/json' -d '{"message":"Who is the CTO?"}'

# per service (run inside services/<name>, or add --project services/<name>)
uv sync
uv run pytest                           # offline tests: fakes, no keys / DB / network
uv run ruff check . && uv run ruff format .   # shared config: ruff.toml at the repo root
uv run chat ["question"]                # agent-service: orchestrator REPL (needs the MCP servers reachable)
uv run backend-client "question"        # backend: ask the agent service over A2A
```

## Architecture

| Service | Role |
|---|---|
| `services/pgvector` | `pgvector/pgvector:pg17` image plus an init script that creates the `vector` extension. Host port 5433. |
| `services/knowledge-mcp` | FastMCP server (`/mcp`, `/health`) with the tool `search_knowledge_base(query, k)`. Owns `data/*.md`, embeddings and pgvector access. `ingest.py` splits markdown (headers, then 800/100) and loads it with deterministic ids. `uv run ingest` / `docker compose run --rm ingest`. |
| `services/web-search-mcp` | FastMCP server (`/mcp`, `/health`) with the tool `web_search(query, max_results)` over Tavily. Owns `TAVILY_API_KEY`. |
| `services/agent-service` | `a2a/server.py` serves the orchestrator over A2A JSON-RPC (agent card at `/.well-known/agent-card.json`); `a2a/executor.py` maps the A2A `context_id` to the LangGraph `thread_id`. `agents/` holds the orchestrator (`build_orchestrator`, `make_graph` for `langgraph.json`), the RAG graph (`build_rag_graph`: rewrite_query, retrieve, grade_documents, generate or not_found) and the web agent (`build_web_agent`). `mcp_tools.py` adapts the MCP servers (`McpRetriever`, `build_web_search_tool`). `llm.py`: `get_chat_model("orchestrator" \| "worker")` on Groq, `message_text()` strips `<think>` blocks. |
| `services/backend` | FastAPI: `POST /chat`, `POST /chat/stream` (SSE), `GET /health`. `agent_client.py` is the only code that talks to the agent service. |

## Conventions

- Every builder accepts injected `model` / `retriever` / `tools` / sub-graphs / clients. Tests use this with `FakeMessagesListChatModel` (sub-classed with a no-op `bind_tools` for `create_agent`), a fake retriever with `ainvoke`, in-process FastMCP servers, and a fake `AgentClient`. Keep new code injectable the same way.
- The RAG graph and the sub-agent tools are async because MCP calls are async: use `ainvoke` / `astream`.
- If you change `EMBEDDING_MODEL` (in `knowledge_mcp/config.py`), re-run ingest: stored vectors from another model can't be compared with new ones (and `text-embedding-3-small` vectors have 1536 dimensions).
- Network clients (Groq, Postgres, Tavily, OpenAI) are created only when a builder runs with no injected dependency, so importing modules stays side-effect free apart from `load_dotenv`.
- Each service loads the repo-root `.env` for local runs (never overriding real environment variables). In compose, each service receives only the variables it needs.
- The knowledge-base content in `services/knowledge-mcp/data/` is fictional. After you change it, re-run ingest.
- Ruff settings: `ruff.toml` at the repo root (line length 100, rules E, F, I, UP, B).
