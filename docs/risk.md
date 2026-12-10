# Risks

Update when a risk appears, changes or is resolved.

| Risk | Impact | Mitigation | Status |
|---|---|---|---|
| RAG and web paths became async (`ainvoke`) | Sync callers of the graphs break | Builders stay injectable; all tests use `ainvoke`; CLI and executor use `astream` | Mitigated |
| `fastmcp` and a2a-sdk 1.x APIs differ from older examples | Code copied from blogs fails | Read the installed packages before coding; pin via `uv.lock` | Mitigated |
| Conversation memory and A2A task state are in memory (`InMemorySaver`, `InMemoryTaskStore`) | A restart clears conversations; more than one replica breaks memory | Run one agent-service replica; move both to Postgres before scaling | Open |
| No authentication on backend, agent service or MCP servers | Anyone who can reach a port can use your API keys | Keep MCP servers and the agent unpublished or on a private network; add bearer-token auth before exposing the backend | Open |
| More hops per question (backend, agent, MCP) | Higher latency; each service is a failure point | Per-call timeouts (backend 120 s); clear 502/504 errors; healthchecks and `depends_on` | Open |
| Every ingest and RAG query calls the OpenAI embeddings API | Cost and latency; outage breaks search | Small corpus; consider a cache or a local model if volume grows | Open |
| `agent-service` port 9999 is published for dev | Direct access to the agent bypasses the backend | Remove the port mapping in production | Open |
| Agent card URL is fixed to `http://agent-service:9999` | Clients outside compose that follow the card can't reach it | Set `A2A_PUBLIC_URL` to the address callers use | Open |
