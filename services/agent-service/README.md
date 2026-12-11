# agent-service

The orchestrator (`create_agent`) with a RAG graph and a web agent, served over A2A. Chat models and MCP tools are reached through the LiteLLM gateway; runs are traced and prompts managed in Langfuse.

- Agent card `/.well-known/agent-card.json`, JSON-RPC `/a2a/jsonrpc/`, health `/health`, port 9999. Registered in LiteLLM as agent `nimbus-assistant`.
- Env: `LITELLM_BASE_URL`, `LITELLM_API_KEY`, `ORCHESTRATOR_MODEL` / `WORKER_MODEL` (gateway aliases), optional `KNOWLEDGE_MCP_URL` / `WEB_SEARCH_MCP_URL` / `MEMORY_MCP_URL` (default: `{LITELLM_BASE_URL}/mcp/<server>`), optional `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` (unset = no tracing, built-in prompts), `A2A_PUBLIC_URL`.
- Memory: `checkpointer.py` (`CHECKPOINT_BACKEND=memory` or `redis` with `AGENT_REDIS_URL`, idle expiry `CHECKPOINT_TTL_MINUTES`), `context.py` (tenant/user from A2A message metadata; thread id `<tenant>:<user>:<context_id>`), `memory.py` (long-term recall middleware and `remember` / `recall` tools through memory-mcp; `MEMORY_ENABLED`). `DEFAULT_TENANT_ID` / `DEFAULT_USER_ID` apply when metadata is missing.
- `tracing.py`: one Langfuse trace per run (session = A2A context id). `prompts.py`: prompts from Langfuse (label `production`) with built-in fallbacks. `uv run seed-prompts` creates missing prompts.
- Run from source: `uv sync && uv run agent-service`. REPL: `uv run chat ["question"]`. Tests: `uv run pytest`.
- `langgraph.json` loads the orchestrator in LangGraph Studio (`langgraph dev`).
