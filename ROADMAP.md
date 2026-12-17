# Roadmap

Milestones that built this repo, and what comes next. Read it with [docs/specs.md](docs/specs.md): the spec says *what* the system is and how each part works, and this file says *in what order* it was built. The two together are enough to rebuild the project, with changes if you like. See the spec's **Rebuild guide**.

**Updating this file**
- Tick an item (`- [x]`) in the same task that finishes it. Add a dated line to the change log in `docs/specs.md` for spec or design changes.
- New work goes in as unchecked items under an open milestone, or as a new milestone at the end. Don't renumber finished milestones.
- Open items come from the risks marked *Open* in [docs/risk.md](docs/risk.md). When you close one, update its row there too.

Legend: `- [x]` done · `- [ ]` planned · *(partial)* started but not finished

---

## Done

### M0: Single-agent prototype
Goal: one Python package that answers Nimbus Robotics questions from a knowledge base or the web.
- [x] uv project, `.env.example`, `.gitignore`
- [x] Orchestrator with "sub-agents as tools": RAG agent (LangGraph `StateGraph`) and web agent (`create_agent` + Tavily)
- [x] Chat models on Groq; embeddings moved from local sentence-transformers to OpenAI `text-embedding-3-small` (image 12.4 GB → 644 MB)
- [x] pgvector store and markdown ingest of the fictional knowledge base
- [x] A2A server (client, executor, server) and Dockerfile + compose
- [x] First docs: README, setup guide, HLD, references; `update-hld` skill

### M1: Multi-service split
Goal: one folder, uv project, Dockerfile and test suite per service, talking only over the network.
- [x] Shared `ruff.toml` at the repo root
- [x] `services/pgvector`: Postgres 17 + `vector` extension (init scripts)
- [x] `services/knowledge-mcp`: FastMCP `search_knowledge_base` + `ingest` job (header split, 800/100 chunks, deterministic ids)
- [x] `services/web-search-mcp`: FastMCP `web_search` over Tavily
- [x] `services/backend`: FastAPI `POST /chat`, `POST /chat/stream` (SSE), `GET /health`; speaks only A2A
- [x] `services/agent-service`: orchestrator over A2A, async MCP adapters (`McpRetriever`, web search tool)
- [x] Root compose for the multi-service layout; specs and risk docs; HLD rewritten for four services

### M2: Platform: AI gateway and observability
Goal: every LLM, embedding, MCP and A2A call goes through one gateway, and every run is traced.
- [x] `infra/platform`: platform Postgres (databases `langfuse`, `litellm`) and Redis
- [x] `infra/langfuse`: self-hosted Langfuse v4 (web, worker, ClickHouse, SeaweedFS S3, headless init)
- [x] `infra/litellm`: aliases `orchestrator-llm` / `worker-llm` / `text-embedding-3-small`, retries and fallbacks, MCP servers, A2A agent `nimbus-assistant`
- [x] agent-service calls models and MCP through LiteLLM; `langchain-groq` removed
- [x] One Langfuse trace per run (session = A2A context id)
- [x] Prompts managed in Langfuse (label `production`) with built-in fallbacks; `seed-prompts` job
- [x] knowledge-mcp embeds through the gateway; backend calls the agent through the LiteLLM A2A gateway
- [x] Verified end to end: 13 containers healthy, prompts seeded, 22 chunks ingested, KB and web answers, traces in Langfuse

### M3: Config and compose hygiene
Goal: each platform folder owns its secrets; the root compose only includes other files.
- [x] `infra/{platform,langfuse,litellm}/.env.example`, with each folder's own secrets
- [x] Our services moved to `services/compose.yml`; each include reads only the `.env` files it needs
- [x] Documented the tools profile (`docker compose --profile tools build`)

### M4: Memory and multi-tenancy
Goal: durable conversations and per-user long-term memory, isolated by tenant and user.
- [x] `services/memory-mcp`: `save_memory`, `search_memories`, `list_memories`, `delete_memory`, `forget_user` over LangGraph `AsyncPostgresStore` (pgvector index, `memorydb`), optional TTL
- [x] pgvector creates the `memorydb` database on first start
- [x] Backend reads `X-Tenant-Id` / `X-User-Id` and sends them as A2A metadata
- [x] Durable conversations: `agent-redis` (Redis 8) checkpointer with TTL; `thread_id = <tenant>:<user>:<contextId>`; `SummarizationMiddleware`
- [x] Orchestrator: `MemoryRecallMiddleware` (top 5 per turn) + `remember` / `recall` tools; `orchestrator-memory` prompt
- [x] Compose adds `memory-mcp` and `agent-redis`; `memory_mcp` registered in LiteLLM
- [x] Docs: HLD, specs, risks, references, setup, README, CLAUDE.md

### M5: Demo frontend *(partial)*
Goal: a Streamlit UI that demos and administers the stack without becoming the product UI.
- [x] `services/demo-frontend`: Chat (stream or blocking, identities, conversations), Memory (memory-mcp admin), Tools (raw MCP), Scenarios (isolation and memory scripts), System (health, agent card)
- [x] All pre-canned inputs in `presets.py`; offline `AppTest` tests with fake clients
- [x] Compose service (:8501), `FRONTEND_LITELLM_API_KEY`, `FRONTEND_PORT`; docs updated
- [x] Image built; System page checked against the running stack
- [x] Commit `services/demo-frontend/` and the related doc changes
- [ ] Walk through the Chat, Memory and Scenarios pages against the full stack with real keys
- [x] `ROADMAP.md` added and `docs/specs.md` expanded into a rebuild spec

---

## Next

### M6: Verification and security *(partial)*
Goal: close the open trust gaps before anything leaves localhost.
- [x] Verify end to end that the LiteLLM A2A gateway forwards message metadata (`tenant_id`, `user_id`). Verified with v1.113.2; agent-service logs `run identity ... metadata=yes`
- [x] Auth proxy in front of the backend that sets `X-Tenant-Id` / `X-User-Id` and strips client copies (`services/auth-proxy`, JWT via JWKS or HS256, `mint-token`), and backend `TRUSTED_PROXY_SECRET` (`X-Proxy-Secret`, else 401)
- [ ] Per-service LiteLLM virtual keys with MCP access lists (no master key in services) *(partial: `mint_keys.py` + policies (M11), `check_keys.py`, and `compose.prod.yml` requires the keys; still to be minted on the running stack and checked with `check_keys.py`)*
- [ ] Scoped `FRONTEND_LITELLM_API_KEY` (the three MCP servers and the agent only) *(partial: policy in `key_policies.json`, check in `check_keys.py`; mint with the others)*
- [x] Production overlay `compose.prod.yml` without the 9999 (agent-service), 5433 (pgvector) and 8080 (backend) ports; auth-proxy is the only public API port; demo-frontend in profile `demo`
- [x] Non-default pgvector credentials outside dev (`PGVECTOR_USER` / `PGVECTOR_PASSWORD`, required by the overlay)
- [x] Memory poisoning and PII review: stricter `orchestrator-memory`, recalled memories framed as notes, `mcp-args-secrets` (`pre_mcp_call`) guardrail; delete and forget flows documented (specs 7.5)
- [ ] Auth for agent-service itself (today it relies on the internal network; the overlay unpublishes 9999)

### M7: Reliability and performance
Goal: replica-safe agent and fewer, cheaper calls per question.
- [ ] Move the A2A task store from `InMemoryTaskStore` to Redis or Postgres (`tasks/get` and resubscribe across replicas)
- [ ] Reuse MCP sessions in `call_mcp_tool` instead of opening one per call
- [ ] Purge a user's conversation checkpoints in `agent-redis` together with `forget_user` (today they only expire by TTL)
- [ ] Cut the per-chunk grading cost (one batched or single-call grade instead of k calls)
- [ ] HNSW index on the pgvector collection before the corpus passes a few thousand chunks
- [ ] Load test through the backend (latency per hop, Groq rate limits)

### M8: Observability privacy (OTel Collector gateway)
Goal: no raw PII stored in Langfuse. An OpenTelemetry Collector sits between both trace producers (LiteLLM and agent-service) and Langfuse, and masks PII in span attributes before they are stored. Regex masking catches structured PII (email, phone, card, national IDs, IBAN, IPs, API keys) but not free-text names or addresses. It covers traces only: the LLM provider still sees the raw prompt.
- [ ] `infra/otel-collector/` (included from the root compose): `otel/opentelemetry-collector-contrib` pinned by `OTEL_COLLECTOR_IMAGE_TAG`, OTLP/HTTP receiver on :4318, health check on :13133, depends on `langfuse-web`
- [ ] `config.yaml`: traces pipeline `memory_limiter` → `redaction` (`allow_all_keys`, `blocked_values` regexes, `summary: silent`) → `transform` (OTTL `replace_pattern` extras) → `batch` → `otlphttp` exporter to `langfuse-web:3000/api/public/otel` with Basic auth from the `LANGFUSE_INIT_PROJECT_*` keys
- [ ] Point LiteLLM `LANGFUSE_OTEL_HOST` at the collector (check the path it appends; set `traces_url_path` on the receiver if needed)
- [ ] Send agent-service spans to the collector through a new `LANGFUSE_OTEL_ENDPOINT` (custom span exporter in `tracing.py`; unset means straight to Langfuse) and keep prompt REST calls (`PromptProvider`, `seed-prompts`) on `LANGFUSE_BASE_URL`; injectable, no-op without keys, offline test
- [ ] Env and docs: `OTEL_COLLECTOR_IMAGE_TAG` and `LANGFUSE_OTEL_ENDPOINT` in `.env.example`; specs (env table, PII handling), risk (PII-in-traces reduced, regex-only gap), setup; `update-hld`
- [ ] Verify: a chat with an email and a card number shows `****` in both the LiteLLM generation and the `nimbus-assistant` trace; sessions and prompt links still work; `seed-prompts` still succeeds; with the collector stopped, chat requests still succeed
- [ ] Phase 2: NER-based masking (Presidio) for names and addresses (Langfuse server-side masking or SDK `mask=`). LiteLLM side done via the `pii-ner-logs` guardrail (M11; Langfuse effect unverified); agent-service spans still open

### M9: Cost and latency
Goal: don't pay twice for the same answer.
- [ ] LiteLLM response caching (`cache_params`, Redis) for embeddings and deterministic calls
- [ ] Measure the cache hit rate and its effect on cost in Langfuse

### M10: Production hardening
Goal: run beyond a single dev machine.
- [ ] CI: `ruff check`, `ruff format --check` and `pytest` per service on every PR
- [ ] Evals: routing accuracy (KB, web or both) and RAG answer quality on a fixed question set, tracked in Langfuse
- [ ] LiteLLM: 2+ replicas behind a load balancer (state is already in Postgres and Redis)
- [ ] Langfuse: Helm chart or managed ClickHouse + S3, with backups
- [ ] Backups for pgvector (`vectordb`, `memorydb`) and `agent-redis`
- [ ] Image-tag upgrade checklist (LiteLLM `mcp_servers` / `agents` schema, Langfuse v4 API; re-run `infra/litellm/custom_guardrails` tests against the new LiteLLM version; bump `PRESIDIO_IMAGE_TAG` deliberately)

### M11: Guardrails and policies via the LiteLLM gateway *(partial)*
Goal: every call that passes through the gateway is checked and limited centrally, so services need no guardrail code of their own. M8 keeps PII out of traces; this milestone keeps it away from the LLM provider and stops unsafe input and output. Built on LiteLLM's built-in content filter, Presidio, OpenAI moderation and our own custom guardrails (checked against the pinned v1.113.2); per-key guardrails are Enterprise-only, so guardrails are global (`default_on`).
- [x] `guardrails:` section in `infra/litellm/config.yaml` (four `default_on` content-filter guardrails at first, now 11 with Presidio, moderation and custom ones); documented in specs 7.9
- [x] PII before the provider: card numbers, IBANs, passports and API keys blocked, emails and phones masked (`input-pii-secrets`, `pre_call`)
- [x] Phase 2 Presidio (`infra/presidio`): high-risk entities (SSN, passport, bank number, medical license, NHS, crypto) blocked before the provider (`input-pii-highrisk`), IP masked; names and locations masked in logs only (`pii-ner-logs`, by design: the KB needs names)
- [x] OpenAI moderation on input and output (`content-safety-input` / `content-safety-output`, `omni-moderation-latest`)
- [x] Custom guardrails project `infra/litellm/custom_guardrails` (`invisible-unicode`, `canary-leak`) with 30 tests
- [x] agent-service recognises Presidio and moderation blocks (`BLOCK_MARKERS`) as policy blocks
- [ ] Verify `pii-ner-logs` masks names in Langfuse with `LITELLM_OTEL_V2` (the exporter may read the pre-mask payload)
- [ ] Verify the Presidio thresholds (bank number, passport 0.4) on a running analyzer
- [x] Guardrail blocks on the A2A hop (backend -> agent, or the answer on its way back) become the generic refusal (backend `guardrail_block_text`, 422 `policy_blocked`) instead of a 502 that carried the reason
- [ ] Verify that end to end on the running stack (SSN and a moderation-flagged message through `/chat`)
- [x] Prompt-injection and jailbreak check on user input (`input-prompt-injection`, `pre_call`)
- [x] Indirect prompt injection: `mcp-result-injection` (`post_mcp_call`) on web, KB and memory results; agent-service withholds blocked results instead of failing the run
- [x] Output checks (`output-safety`, `post_call`): harmful categories and leaked secrets
- [x] Per-key policies: `infra/litellm/key_policies.json` + `mint_keys.py` (models, MCP servers, agents, rpm/tpm, budget)
- [ ] Mint the keys on the running stack and verify the access lists with `check_keys.py` (needs the master key; setup.md step 6). Same task as the M6 keys item
- [x] Failure behaviour: generic refusal without the reason (A2A `REJECTED`, backend 422 `policy_blocked`, frontend warning); the blocked turn is rolled back. Fail-open/closed does not apply: the filter runs inside the gateway
- [x] Guardrail results in Langfuse: agent trace WARNING `guardrail_blocked: <rule>`
- [ ] Check that LiteLLM's own spans show `guardrail_information` (masked entities) in Langfuse
- [x] Demo-frontend Guardrails prompts and scenario
- [ ] Red-team question set in the M10 evals, including moderation, Presidio and canary cases
- [ ] Rebuild agent-service, backend and demo-frontend images and run the Guardrails scenario end to end
- [x] Docs: specs, risk, setup (steps 6 and 7, troubleshooting), CLAUDE.md
- [x] `mcp-args-secrets` (`pre_mcp_call`): cards, IBANs and API keys blocked in MCP tool arguments (added in M6; verified live on `save_memory`)

### M12: Local code quality (SonarQube)
Goal: static analysis, security hotspots and test coverage for every Python service on a local SonarQube server. Local only: no CI and no PR decoration (Community Build analyses one branch).
- [x] `infra/sonarqube/compose.yml`: its own compose project (not in the root compose), `sonarqube` Community Build pinned by `SONARQUBE_IMAGE_TAG` on :9000, a dedicated `sonar-postgres`, and a `sonar-scanner` CLI container (profile `scan`)
- [x] One SonarQube project per service (`services/*/sonar-project.properties`, key `nimbus-<service>`)
- [x] Coverage with `pytest-cov` (dev dependency, `relative_files = true` so the Linux scanner resolves the paths) and Ruff findings imported as external issues
- [x] `scripts/sonar-scan.sh`: tests + coverage, Ruff JSON with relative paths, then the scanner, per service
- [x] Docs: setup step 8 and troubleshooting, specs, HLD, CLAUDE.md
- [ ] Triage the first report: fix or accept the issues and hotspots, then set a quality gate (for example no new bugs or vulnerabilities, coverage on new code)

### M13: AI content provenance and watermarking *(partial)*
Goal: every answer and exported document is marked as AI-generated: a visible disclosure, an Ed25519-signed provenance record and format-native metadata. No statistical watermark, because the model is hosted and that needs logits. Aligned with EU AI Act Art. 50, the EU Code of Practice on marking AI content and NIST AI 100-4.
- [x] Signed provenance record on every answer (agent-service `provenance.py`, artifact metadata)
- [x] Backend `ai_generated` / `provenance` fields and `X-AI-Generated` header
- [x] `POST /export` (md, pdf, docx) with provenance verification and embedded metadata
- [x] Auth-proxy forwards `/export`
- [x] Demo-frontend AI badge and export popover
- [x] Prod overlay requires `PROVENANCE_SIGNING_KEY`, `PROVENANCE_PUBLIC_KEY`, `PROMPT_CANARY`
- [ ] Generate keys and verify end to end that the LiteLLM A2A gateway passes artifact metadata through
- [ ] Key rotation (multiple kids / public key set)
- [ ] C2PA Content Credentials for PDF exports (`c2pa-python`, cert on the C2PA trust list, key in KMS)
- [ ] C2PA for DOCX and Markdown when the SDK supports them
- [ ] Statistical text watermark (SynthID) only if models are self-hosted
- [ ] Legal review: provider vs deployer under EU AI Act Art. 50
- [ ] PDF Unicode font (core fonts replace non-cp1252 chars with `?`)
