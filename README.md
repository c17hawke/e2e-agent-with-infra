# e2e-agent-with-infra

A multi-service agent system built with **LangGraph 1.x**, **LangChain 1.x**, **A2A** and **MCP**, behind a **LiteLLM** AI gateway and observed with self-hosted **Langfuse**. Each service has its own folder, dependencies and Docker image; one root `docker-compose.yml` includes `infra/*/compose.yml` and `services/compose.yml` and runs them all.

| Service | What it does |
|---|---|
| [`services/demo-frontend`](services/demo-frontend) | Streamlit demo UI with pre-canned inputs everywhere: chat (streaming, identities, conversations), memory admin, raw MCP tools, scripted scenarios, health and the agent card. |
| [`services/auth-proxy`](services/auth-proxy) | The public chat entry point in production. It verifies a Bearer JWT (an IdP's JWKS, or HS256 in dev with `mint-token`), sets the identity headers from its claims, strips client copies, and relays to the backend, SSE included. |
| [`services/backend`](services/backend) | FastAPI chat API (`/chat`, `/chat/stream` SSE, `/export` to Markdown / PDF / DOCX). Answers are marked AI-generated with a signed provenance record. Reads `X-Tenant-Id` / `X-User-Id` (only from the auth proxy when `TRUSTED_PROXY_SECRET` is set) and talks to the agent over A2A, through the gateway. |
| [`services/agent-service`](services/agent-service) | Orchestrator, RAG graph and web agent, served over **A2A**. Traced in Langfuse; prompts managed in Langfuse. Conversations are checkpointed in its own Redis (`agent-redis`). |
| [`services/knowledge-mcp`](services/knowledge-mcp) | FastMCP server over pgvector (`text-embedding-3-small` via the gateway), plus the ingest job and the fictional *Nimbus Robotics* corpus. |
| [`services/memory-mcp`](services/memory-mcp) | FastMCP server for per-user long-term agent memory (LangGraph store on pgvector, embeddings via the gateway). |
| [`services/web-search-mcp`](services/web-search-mcp) | FastMCP server over Tavily web search. |
| [`services/pgvector`](services/pgvector) | Postgres 17 with the `vector` extension (databases `vectordb` and `memorydb`). |
| [`infra/litellm`](infra/litellm) | LiteLLM gateway: all chat and embedding models (Groq, OpenAI), the MCP servers and the A2A agent, with keys, retries, spend and guardrails (PII, secrets, prompt injection, invisible Unicode, MCP arguments and results, moderation, output checks, prompt canary). Per-service keys: `mint_keys.py`, checked with `check_keys.py`. |
| [`infra/presidio`](infra/presidio) | Presidio analyzer and anonymizer (PII detection for the gateway guardrails; internal only). |
| [`infra/langfuse`](infra/langfuse) | Langfuse v4 (org *Demo-org*, project *Project-One*): tracing and prompt management, on ClickHouse and SeaweedFS (S3). |
| [`infra/platform`](infra/platform) | Postgres (Langfuse + LiteLLM databases) and Redis. |
| [`infra/sonarqube`](infra/sonarqube) | Optional local SonarQube (Community Build, :9000) for code quality and coverage of the Python services; its own compose project, run with [`scripts/sonar-scan.sh`](scripts/sonar-scan.sh) (see [setup step 8](docs/setup.md#8-code-quality-with-sonarqube-optional-local-only)). |

```mermaid
flowchart LR
    U[demo-frontend] --> B
    U -. "MCP admin, agent card" .-> G
    C[Client] -- JWT --> AP[auth-proxy] --> B[backend]
    B -- A2A --> G[LiteLLM gateway]
    G -- A2A --> A[agent-service]
    A -- "LLM + MCP" --> G
    G -- MCP --> K[knowledge-mcp] --> P[(pgvector)]
    G -- MCP --> W[web-search-mcp] --> T[Tavily]
    G -- MCP --> M[memory-mcp] --> P
    A --> R[(agent-redis)]
    G --> L[Groq / OpenAI]
    G --> PR[Presidio]
    A -. traces, prompts .-> LF[Langfuse]
    G -. traces, cost .-> LF
```

Design: [docs/HLD.md](docs/HLD.md) · Spec (rebuild-grade): [docs/specs.md](docs/specs.md) · Roadmap: [ROADMAP.md](ROADMAP.md) · Risks: [docs/risk.md](docs/risk.md) · Sources: [docs/reference.md](docs/reference.md)

## Quick start

> Full guide with prerequisites, environment variables and troubleshooting: **[docs/setup.md](docs/setup.md)**.

```bash
cp .env.example .env                    # provider keys (Groq, OpenAI, Tavily) and AGENT_REDIS_PASSWORD
for d in platform langfuse litellm; do cp infra/$d/.env.example infra/$d/.env; done  # generate the secrets
docker compose up -d --build            # wait until `docker compose ps` shows everything healthy
docker compose run --rm seed-prompts    # create the agent prompts in Langfuse
docker compose run --rm ingest          # load the knowledge base (first time, or after editing data)

curl -X POST http://localhost:8080/chat -H "content-type: application/json" \
  -H "X-Tenant-Id: acme" -H "X-User-Id: alice" \
  -d '{"message": "Who is the CTO of Nimbus Robotics?"}'
```

Or open the demo UI at http://localhost:8501 and click the pre-canned prompts. Example questions: "How many PTO days can I carry over?" (knowledge base), "What's the latest LangGraph release?" (web), "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA." (both).

| What | URL |
|---|---|
| Demo UI (Streamlit) | http://localhost:8501 |
| Chat API | http://localhost:8080 (`/chat`, `/chat/stream`, `/docs`) |
| Langfuse (traces, prompts) | http://localhost:3000 |
| LiteLLM gateway (API, admin UI `/ui`) | http://localhost:4000 (`/v1/...`, `/mcp/<server>`, `/a2a/nimbus-assistant`) |
| Auth proxy (Bearer JWT) | http://localhost:8090 in dev; on 8080 in production instead of the backend |
| A2A agent, direct (dev) | http://localhost:9999/.well-known/agent-card.json |

Pass the returned `conversation_id` back to continue a conversation; in Langfuse it is the session ID. Conversations persist in Redis (idle expiry 7 days), and per-user long-term memory is keyed by the two identity headers. In dev the backend trusts those headers. For production, run the overlay `docker compose -f docker-compose.yml -f compose.prod.yml up -d` ([setup step 9](docs/setup.md#9-production-overlay)). Then only the auth proxy is published, the backend accepts identity only from it, every service needs its own scoped gateway key, and the dev ports 9999 and 5433 are closed (see [docs/risk.md](docs/risk.md)).

## Development

Each service is its own [uv](https://docs.astral.sh/uv/) project:

```bash
cd services/<name>
uv sync
uv run pytest                           # offline tests with fakes: no keys, database or network
uv run ruff check . && uv run ruff format .
```

Local static analysis and coverage for all services: SonarQube, see [docs/setup.md](docs/setup.md) step 8 (`bash scripts/sonar-scan.sh`).

Rules for contributors and for Claude Code are in [CLAUDE.md](CLAUDE.md).
