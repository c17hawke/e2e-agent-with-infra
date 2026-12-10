# web-search-mcp

FastMCP server over Tavily web search.

- Tool `web_search(query, max_results=5)` returns `[{title, url, content}]`. Endpoint `/mcp`, health `/health`, port 8000.
- Env: `TAVILY_API_KEY`.
- Run from source: `uv sync && uv run web-search-mcp` (set `MCP_PORT` to change the port). Tests: `uv run pytest`.
