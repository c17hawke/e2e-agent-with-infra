# memory-mcp

FastMCP server for per-user long-term (cross-session) agent memory, stored in a LangGraph store over Postgres/pgvector.

- Tools (`tenant_id` and `user_id` are always the first two arguments and are supplied by the calling service, never by end users): `save_memory(tenant_id, user_id, content, kind="fact")`, `search_memories(tenant_id, user_id, query, k=5)`, `list_memories(tenant_id, user_id, limit=20)`, `delete_memory(tenant_id, user_id, memory_id)`, `forget_user(tenant_id, user_id)`. Endpoint `/mcp`, health `/health`, port 8000.
- Isolation: items live under the namespace `("tenant", tenant_id, "user", user_id, "memories")`, so tenants and users never see each other's memories. Saving the same text twice stores it once.
- Env: `LITELLM_BASE_URL`, `LITELLM_API_KEY` (embeddings via the gateway, model `text-embedding-3-small`), `MEMORY_DATABASE_URL` (default `postgresql://postgres:postgres@localhost:5433/memorydb`; the database and the `vector` extension are created at startup), `MEMORY_TTL_DAYS` (unset or 0 = never expire; reading a memory renews it), `MCP_HOST` / `MCP_PORT`.
- Registered in LiteLLM as MCP server `memory_mcp` (`/mcp/memory_mcp`).
- Run from source: `uv sync && uv run memory-mcp`. Tests: `uv run pytest`.
