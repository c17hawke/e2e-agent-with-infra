# agent-service

The orchestrator (`create_agent`) with a RAG graph and a web agent, served over A2A. Its tools come from the MCP servers.

- Agent card `/.well-known/agent-card.json`, JSON-RPC `/a2a/jsonrpc/`, health `/health`, port 9999.
- Env: `GROQ_API_KEY`, `GROQ_MODEL_01`, `GROQ_MODEL_02`, `KNOWLEDGE_MCP_URL`, `WEB_SEARCH_MCP_URL`, `A2A_PUBLIC_URL`.
- Run from source: `uv sync && uv run agent-service`. REPL: `uv run chat ["question"]`. Tests: `uv run pytest`.
- `langgraph.json` loads the orchestrator in LangGraph Studio (`langgraph dev`).
