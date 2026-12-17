# Risks

Update when a risk appears, changes or is resolved.

| Risk | Impact | Mitigation | Status |
|---|---|---|---|
| RAG and web paths became async (`ainvoke`) | Sync callers of the graphs break | Builders stay injectable; all tests use `ainvoke`; CLI and executor use `astream` | Mitigated |
| `fastmcp`, a2a-sdk 1.x, Langfuse SDK v5 and LiteLLM APIs differ from older examples | Code or config copied from blogs fails | Read the installed packages / running images before coding; pin via `uv.lock` and image tags | Mitigated |
| Conversation memory is now in Redis (`agent-redis`), shared by replicas and kept across restarts. A2A task state is still in memory (`InMemoryTaskStore`) | `tasks/get` / resubscribe break with more than one replica; the backend streams in one request and never calls them, so its flow is fine | Move the task store to Redis/Postgres before exposing those calls | Open (checkpointer part resolved) |
| Redis checkpoint durability (AOF `everysec`) | Up to about 1 s of writes lost on a crash | Acceptable for chat history; use `appendfsync always` if not | Accepted |
| Identity headers (`X-Tenant-Id` / `X-User-Id`) are trusted | If the backend is reachable without the auth proxy, anyone can claim any user and read their memories | `services/auth-proxy` verifies a JWT, sets the headers from its claims and strips client copies; the backend honours them only with the proxy's `X-Proxy-Secret` (`TRUSTED_PROXY_SECRET`, else 401); `compose.prod.yml` requires the secret and unpublishes the backend; thread ids are also scoped by user. Verified live (spoofed headers ignored, direct backend 401). In dev the secret is unset, so the backend still trusts headers on :8080 | Mitigated (prod overlay) |
| JWT verification setup (auth-proxy) | A leaked `AUTH_JWT_SECRET` lets anyone mint tokens for any user; a wrong IdP config refuses everyone | HS256 secret is for dev; use an IdP via `AUTH_JWKS_URL` in production (asymmetric only, `exp` required, `aud` / `iss` checked when set); no verifier = 503 (fail closed) | Open |
| LiteLLM A2A gateway might drop message metadata | If dropped, every user falls back to the `DEFAULT_*` identity and shares memory | Verified on 2026-12-12 with LiteLLM `v1.113.2`: metadata arrives (agent-service logs `run identity ... metadata=yes`). Re-check that log line after bumping `LITELLM_IMAGE_TAG`; `DEFAULT_USER_ID=anonymous` keeps a fallback user out of long-term memory | Resolved |
| Memory poisoning or personal data stored in long-term memory | Wrong or sensitive facts shape later answers; injected "rules" persist across conversations | `orchestrator-memory`: save only self-stated facts, never instructions, third-party or tool content, or secrets; recalled memories framed as notes, not instructions; `mcp-args-secrets` (`pre_mcp_call`) blocks cards, IBANs and API keys in any memory write; `delete_memory` / `forget_user` (specs 7.5), optional `MEMORY_TTL_DAYS`. Verified: instruction-style memory refused, card / IBAN / key writes blocked. Still prompt-based for poisoning, and names or health data are not detected (no NER) | Mitigated (partially) |
| `forget_user` does not purge conversation checkpoints | A forgotten user's chat history stays in `agent-redis` until `CHECKPOINT_TTL_MINUTES` expires | Short TTL if needed; a per-user checkpoint purge is planned (roadmap M7) | Open |
| memory-mcp trusts the tenant and user arguments of any caller that can reach `/mcp/memory_mcp` | A holder of a LiteLLM key with MCP access can read any user's memories | Per-service LiteLLM keys with MCP access lists from `infra/litellm/mint_keys.py` (setup.md step 6): only agent-service and demo-frontend keys reach memory-mcp | Mitigated once the keys are minted and set |
| demo-frontend holds a gateway key with MCP access and has no login | Anyone who can open :8501 can read, change or erase any user's memories and spend LLM quota | Demo only: keep it on localhost or a private network; give it the scoped virtual key `mint_keys.py` creates (`FRONTEND_LITELLM_API_KEY`: the three MCP servers and the agent only, no models, 60 rpm; check with `check_keys.py`); `compose.prod.yml` does not start it (profile `demo`) and gives it no master-key fallback | Mitigated (prod overlay); open in dev |
| LiteLLM is a single point of failure for every hop (LLM, embeddings, MCP, A2A) | Gateway down = whole system down | Healthcheck, `restart: unless-stopped`; for production run 2+ replicas behind a load balancer (state is already in Postgres + Redis) | Open |
| No authentication on backend and agent-service | Anyone who can reach them can spend your quota; port 9999 bypasses the gateway's keys | `compose.prod.yml` publishes neither (only auth-proxy); the backend needs `X-Proxy-Secret` there. agent-service still has no auth of its own: anything on the internal network can call it directly | Mitigated (prod overlay); open on the internal network |
| Dev defaults: all services use the LiteLLM master key; pgvector uses `postgres/postgres` | One leaked key = full gateway admin | `mint_keys.py` mints per-service virtual keys (setup.md step 6) and `check_keys.py` verifies their access lists; `compose.prod.yml` requires every key (no master-key fallback) and `PGVECTOR_PASSWORD` | Mitigated (prod overlay); keys still to be minted on each deployment |
| Guardrails are layered: regex / keyword content filter, Presidio for high-risk identifiers, OpenAI moderation, custom checks (all `default_on`) | Reworded injections, names and addresses still pass (names and places only masked in logs, by design: the KB holds employee names, so they reach the provider); unusual harmless text can be blocked (false positive); `pre_call` also masks emails inside KB chunks | Content filter, `input-pii-highrisk` (SSN, passport, bank, medical licence, NHS, crypto), moderation in and out, `invisible-unicode` and `canary-leak` (`infra/litellm/config.yaml`); blocked turns rolled back; tune rules on false positives (setup.md troubleshooting) | Mitigated (partially) |
| Guardrails fail closed on Presidio or OpenAI moderation outages | If an analyzer / anonymizer container or the moderation call is down, every chat request fails (500 / 502 from the gateway) | Accepted: failing open would let PII through. litellm waits for both Presidio containers to be healthy; `restart: unless-stopped`; check `docker compose ps` first when chat fails | Accepted |
| OpenAI moderation adds a call to every chat and embedding request, and Presidio needs about 1.5 GB RAM | Added latency and cost, shared OpenAI rate limits, a bigger footprint | `during_call` mode runs it in parallel with the LLM call; the moderation endpoint is free; scale Presidio separately (stateless, so replicas are possible); limits set in `infra/presidio/compose.yml` | Open |
| Custom guardrail code runs inside the gateway that holds the provider keys | A bug or a malicious change to `custom_guardrails` could leak keys or break every call | Mounted read-only; small, tested uv project pinned to the image's LiteLLM version; review changes like gateway config | Mitigated |
| `pii-ner-logs` masking may not reach Langfuse | With `LITELLM_OTEL_V2` the exporter may read the payload before masking, so names could stay in traces | Unverified: check a trace after enabling; keep PII out of prompts where possible | Open |
| A streamed answer blocked mid-stream | Chunks already sent to the client cannot be retracted; stream guardrails scan every 5 chunks and end the stream with an error frame | The agent-service to gateway path is not streamed for chat completions; canary-leak holds streamed responses until checked; the backend maps block errors to `policy_blocked` | Accepted |
| A block on the backend to agent A2A hop (chat-mode guardrails also run on the A2A route) | The gateway's error text, with the reason, could be shown as a 502 | `guardrail_block_text()` in `backend/agent_client.py` scans the exception chain for the guardrail markers and raises `AgentRejectedError` (422 `policy_blocked`, generic refusal; reason only in logs). Keep its markers in step with agent-service `BLOCK_MARKERS` | Mitigated |
| Provenance signing key compromised or missing | A leaked `PROVENANCE_SIGNING_KEY` lets anyone forge "verified" records; without the key, records are unsigned | Key only in agent-service (backend holds the public key); `kid` allows rotation; `compose.prod.yml` requires both keys; unsigned records are labelled `unsigned`, never `verified`; the record holds no personal data | Mitigated (prod overlay) |
| AI-generated marking can be removed | Metadata and the disclosure footer are lost once text is copied; there is no statistical watermark (it needs logit control, which a hosted model behind LiteLLM does not give) | Layered marking per NIST AI 100-4: visible disclosure, signed record, format-native metadata in exports; C2PA manifests are future work. Whether Nimbus is a provider or a deployer under EU AI Act Art. 50 is an open legal question | Accepted |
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
