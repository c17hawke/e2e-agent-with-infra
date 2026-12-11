# Risks

Update when a risk appears, changes or is resolved.

| Risk | Impact | Mitigation | Status |
|---|---|---|---|
| RAG and web paths became async (`ainvoke`) | Sync callers of the graphs break | Builders stay injectable; all tests use `ainvoke`; CLI and executor use `astream` | Mitigated |
| `fastmcp`, a2a-sdk 1.x, Langfuse SDK v5 and LiteLLM APIs differ from older examples | Code or config copied from blogs fails | Read the installed packages / running images before coding; pin via `uv.lock` and image tags | Mitigated |
| Conversation memory and A2A task state are in memory (`InMemorySaver`, `InMemoryTaskStore`) | A restart clears conversations; more than one replica breaks memory | Run one agent-service replica; move both to Postgres before scaling | Open |
| LiteLLM is a single point of failure for every hop (LLM, embeddings, MCP, A2A) | Gateway down = whole system down | Healthcheck, `restart: unless-stopped`; for production run 2+ replicas behind a load balancer (state is already in Postgres + Redis) | Open |
| No authentication on backend and agent-service | Anyone who can reach them can spend your quota; port 9999 bypasses the gateway's keys | Keep both on a private network; remove the 9999 port mapping in production; add auth in front of the backend | Open |
| Dev defaults: all services use the LiteLLM master key; pgvector uses `postgres/postgres` | One leaked key = full gateway admin | Mint per-service virtual keys (`docs/setup.md` step 6); change passwords outside dev | Open |
| Upstream schema drift (LiteLLM `mcp_servers` / `agents`, Langfuse v4 events-only API) | Upgrades silently break registration or reads | Images pinned; re-run the setup.md checks after bumping a tag | Open |
| LiteLLM prefixes MCP tool names; it may drop structured tool output | Tool calls fail or return text only | agent-service resolves the prefixed name and falls back to JSON in text content; covered by tests | Mitigated |
| More hops per question (backend, gateway, agent, gateway, MCP) | Higher latency; more failure points | Timeouts (backend 120 s, gateway 60 s per upstream call), retries 2, `worker-llm` fallback, clear 502/504 errors | Open |
| Langfuse platform is single-node (one ClickHouse, one SeaweedFS, no backups) | Trace and prompt loss on disk failure | Fine for dev/demo; production: Langfuse Helm chart or managed ClickHouse + S3, and backups | Open |
| Langfuse unavailable | No traces; prompts not refreshed | Tracing is optional and never fails a request; prompts fall back to built-in defaults | Mitigated |
| Platform footprint (13 containers, about 6 GB RAM) | Slow or failing first start on small machines | Healthcheck start periods; documented RAM; datastores can be disabled only together with their tool | Open |
| `LITELLM_SALT_KEY` / `LANGFUSE_ENCRYPTION_KEY` lost or changed | Stored credentials become unreadable | Treat as permanent secrets; documented in `infra/litellm/.env.example` and `infra/langfuse/.env.example` | Open |
| Secrets spread over four `.env` files | A missing or stale infra `.env` stops compose; a name set in two files resolves silently | Compose fails fast naming the variable or file; each secret is defined in one file only; root `.env` wins on clashes (documented in `docs/setup.md`) | Mitigated |
| Agent card URL is fixed to `http://agent-service:9999` | Direct clients outside compose can't follow it | Use the gateway (it rewrites the card URL), or set `A2A_PUBLIC_URL` | Mitigated |

## Review: reliability, maintainability, scalability

**Reliability**
- *Better now:*
  - The gateway retries transient errors and 429s, and falls back from `worker-llm` to `orchestrator-llm`.
  - Every service has a healthcheck and `restart: unless-stopped`.
  - Observability is fail-open: tracing and prompt fetches never break a request.
- *Still weak:*
  - In-memory conversation and task state.
  - `call_mcp_tool` opens a new MCP session per call, so there's no connection reuse.
  - Grading makes one LLM call per retrieved chunk (k = 4), which multiplies latency and rate-limit pressure.
  - LiteLLM is a new single point of failure.

**Maintainability**
- *Better now:*
  - Provider and model choices live in one file, `infra/litellm/config.yaml`; the services only know aliases.
  - Prompts are versioned and labelled in Langfuse, with code defaults and a seeding job.
  - Infra is split into `include`d compose files with pinned images.
  - Each service stays its own uv project with offline tests.
- *Watch:*
  - Two fast-moving upstreams: Langfuse ships often and LiteLLM almost daily, so upgrade them on purpose.
  - The same `config.py` pattern is copied in each service. That's acceptable at this size.

**Scalability**
- *Blocker:* agent-service can't run more than one replica until the checkpointer and task store move to Postgres.
- LiteLLM scales horizontally with its shared Postgres and Redis.
- Langfuse's compose deployment is single-node. Scale it with the Helm chart: SeaweedFS is its default store, and ClickHouse can be clustered or managed.
- pgvector: add an HNSW index before the corpus grows past a few thousand chunks.
- Groq free-tier rate limits are the first throughput ceiling. LiteLLM can spread load across more deployments per alias.
