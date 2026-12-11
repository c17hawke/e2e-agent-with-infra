# knowledge-mcp

FastMCP server over the pgvector knowledge base.

- Tool `search_knowledge_base(query, k=4)` returns `[{content, source}]`. Endpoint `/mcp`, health `/health`, port 8000.
- `data/*.md`: fictional Nimbus Robotics corpus. `uv run ingest` (or `docker compose run --rm ingest`) splits it and loads it into collection `nimbus_docs`. Re-running recreates the collection.
- Env: `LITELLM_BASE_URL`, `LITELLM_API_KEY` (embeddings come from the LiteLLM gateway, model `text-embedding-3-small`), `DATABASE_URL`. Registered in LiteLLM as MCP server `knowledge_mcp`.
- Run from source: `uv sync && uv run knowledge-mcp` (set `MCP_PORT` to change the port). Tests: `uv run pytest`.
