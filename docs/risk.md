# Risks

Update when a risk appears, changes or is resolved.

| Risk | Impact | Mitigation | Status |
|---|---|---|---|
| RAG and web paths became async (`ainvoke`) | Sync callers of the graphs break | Builders stay injectable; all tests use `ainvoke`; CLI and executor use `astream` | Mitigated |
| `fastmcp`, a2a-sdk 1.x, Langfuse SDK v5 and LiteLLM APIs differ from older examples | Code or config copied from blogs fails | Read the installed packages / running images before coding; pin via `uv.lock` and image tags | Mitigated |
| Conversation memory is now in Redis (`agent-redis`), shared by replicas and kept across restarts. A2A task state is still in memory (`InMemoryTaskStore`) | `tasks/get` / resubscribe break with more than one replica; the backend streams in one request and never calls them, so its flow is fine | Move the task store to Redis/Postgres before exposing those calls | Open (checkpointer part resolved) |
| Redis checkpoint durability (AOF `everysec`) | Up to about 1 s of writes lost on a crash | Acceptable for chat history; use `appendfsync always` if not | Accepted |
| Identity headers (`X-Tenant-Id` / `X-User-Id`) are trusted | If the backend is exposed without an auth proxy, anyone can read another user's memories | Put an auth proxy in front that sets the headers and strips client copies; thread ids are also scoped by user | Open |
| LiteLLM A2A gateway forwarding of message metadata is not verified end to end | If dropped, every user falls back to the `DEFAULT_*` identity and shares memory | Verify with the setup.md memory steps, or call agent-service directly; set `DEFAULT_USER_ID=anonymous` (no long-term memory) | Open |
| Memory poisoning or personal data stored in long-term memory | Wrong or sensitive facts shape later answers | `orchestrator-memory` prompt guidance, `delete_memory` / `forget_user`, optional `MEMORY_TTL_DAYS` | Open |
| memory-mcp trusts the tenant and user arguments of any caller that can reach `/mcp/memory_mcp` | A holder of a LiteLLM key with MCP access can read any user's memories | Per-service LiteLLM keys with MCP access lists from `infra/litellm/mint_keys.py` (setup.md step 6): only agent-service and demo-frontend keys reach memory-mcp | Mitigated once the keys are minted and set |
| demo-frontend holds a gateway key with MCP access and has no login | Anyone who can open :8501 can read, change or erase any user's memories and spend LLM quota | Demo only: keep it on localhost or a private network; give it the scoped virtual key `mint_keys.py` creates (`FRONTEND_LITELLM_API_KEY`: the three MCP servers and the agent only, no models, 60 rpm); don't publish port 8501 in production | Open |
| LiteLLM is a single point of failure for every hop (LLM, embeddings, MCP, A2A) | Gateway down = whole system down | Healthcheck, `restart: unless-stopped`; for production run 2+ replicas behind a load balancer (state is already in Postgres + Redis) | Open |
| No authentication on backend and agent-service | Anyone who can reach them can spend your quota; port 9999 bypasses the gateway's keys | Keep both on a private network; remove the 9999 port mapping in production; add auth in front of the backend | Open |
| Dev defaults: all services use the LiteLLM master key; pgvector uses `postgres/postgres` | One leaked key = full gateway admin | `infra/litellm/mint_keys.py` mints per-service virtual keys with models, MCP servers, agents, rpm/tpm and budgets (`docs/setup.md` step 6); change passwords outside dev | Open (keys: tooling done, set them per deployment) |
| Guardrails are regex and keyword rules only (LiteLLM built-in content filter, `default_on`) | Names, addresses and reworded injections pass; unusual but harmless text can be blocked (false positive); `pre_call` also masks emails inside KB chunks | Input PII/secrets blocked or masked, prompt-injection keywords blocked on input and on MCP tool results, harmful or secret output blocked (`infra/litellm/config.yaml`); blocked turns rolled back so a conversation stays usable; tune rules on false positives (setup.md troubleshooting); NER masking (Presidio) planned with M8 phase 2 | Mitigated (partially) |
| Guardrail refusals are generic | Users don't learn why a request was declined | Intended (rules can't be probed); the reason is in agent-service logs and the Langfuse trace (WARNING `guardrail_blocked: ...`) | Accepted |
| Upstream schema drift (LiteLLM `mcp_servers` / `agents`, Langfuse v4 events-only API) | Upgrades silently break registration or reads | Images pinned; re-run the setup.md checks after bumping a tag | Open |
| LiteLLM prefixes MCP tool names; it may drop structured tool output | Tool calls fail or return text only | agent-service resolves the prefixed name and falls back to JSON in text content; covered by tests | Mitigated |
| More hops per question (backend, gateway, agent, gateway, MCP) | Higher latency; more failure points | Timeouts (backend 120 s, gateway 60 s per upstream call), retries 2, `worker-llm` fallback, clear 502/504 errors | Open |
| Langfuse platform is single-node (one ClickHouse, one SeaweedFS, no backups) | Trace and prompt loss on disk failure | Fine for dev/demo; production: Langfuse Helm chart or managed ClickHouse + S3, and backups | Open |
| Langfuse unavailable | No traces; prompts not refreshed | Tracing is optional and never fails a request; prompts fall back to built-in defaults | Mitigated |
| Platform footprint (15 containers, about 6 GB RAM) | Slow or failing first start on small machines | Healthcheck start periods; documented RAM; datastores can be disabled only together with their tool | Open |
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
  - In-memory A2A task state (conversations are in Redis now).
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
- agent-service can run several replicas for the backend flow (checkpoints are in Redis); only `tasks/get` / resubscribe need the task store moved out of memory.
- LiteLLM scales horizontally with its shared Postgres and Redis.
- Langfuse's compose deployment is single-node. Scale it with the Helm chart: SeaweedFS is its default store, and ClickHouse can be clustered or managed.
- pgvector: add an HNSW index before the corpus grows past a few thousand chunks.
- Groq free-tier rate limits are the first throughput ceiling. LiteLLM can spread load across more deployments per alias.
