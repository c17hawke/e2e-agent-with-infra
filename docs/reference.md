# References

Sources used for the design: A2A and agent service, MCP, the LiteLLM gateway and self-hosted Langfuse.

## A2A protocol and SDK

- [A2A Python SDK (a2a-python)](https://github.com/a2aproject/a2a-python): the SDK used here (a2a-sdk 1.x).
- [v0.3 to v1.0 migration guide](https://github.com/a2aproject/a2a-python/blob/main/docs/migrations/v1_0/README.md): route factories replace `A2AStarletteApplication`; `AgentInterface` holds the URL; the two mutually exclusive streaming patterns.
- [a2a-sdk on PyPI](https://pypi.org/project/a2a-sdk/): versions and extras (`http-server`).
- [A2A specification](https://a2a-protocol.org/latest/specification/): agent card, JSON-RPC binding, task lifecycle.
- [AWS AgentCore A2A contract](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-a2a-protocol-contract.html): a hosted example of the card path and JSON-RPC over HTTP.

## A2A vs MCP

- [WorkOS: MCP vs A2A](https://workos.com/blog/mcp-vs-a2a)
- [Composio: MCP vs A2A](https://composio.dev/blog/mcp-vs-a2a-everything-you-need-to-know)
- [DigitalOcean: A2A vs MCP](https://www.digitalocean.com/community/tutorials/a2a-vs-mcp-ai-agent-protocols)

MCP connects an agent to tools; A2A connects agents. They are complementary. These sources do not say a product backend should call a single agent over A2A; that is a choice, not a requirement.

## Agent as a separate service

- [LangChain Agent Server](https://docs.langchain.com/langsmith/agent-server): the managed alternative to a custom service.
- [Hackernoon: separate AI agents from your application backend](https://hackernoon.com/agent-graph-engineering-part-2-how-to-separate-ai-agents-from-your-application-backend)
- [LangChain forum: self-hosted multi-agent deployment](https://forum.langchain.com/t/how-should-i-deploy-a-self-hosted-multi-agent-system/3413): start with a single deployment.

## MCP servers (FastMCP) and RAG as a tool

- [FastMCP: HTTP deployment](https://gofastmcp.com/docs/deployment/http): `run(transport="http")`, serving at `/mcp`, binding `0.0.0.0` in a container.
- [pgEdge: RAG server vs MCP server](https://www.pgedge.com/blog/rag-servers-vs-mcp-servers-choosing-the-right-approach-for-ai-powered-database-access): why to expose narrow retrieval, not raw SQL, to a model.
- [DZone: RAG, vector databases and MCP](https://dzone.com/articles/rag-vector-databases-and-mcp): wrapping a vector store in an MCP server for reuse.

## Why not Airflow for ingest

- [Running Airflow in Docker](https://airflow.apache.org/docs/apache-airflow/3.0.6/howto/docker-compose/index.html): asks for at least 4 GB of Docker memory (ideally 8 GB) and runs several services.

Note: the migration guide was read in full. The other pages were only seen as web-search results, so check them before relying on details.

## LiteLLM AI gateway

- [LiteLLM MCP gateway](https://docs.litellm.ai/docs/mcp) and [MCP config reference](https://docs.litellm.ai/docs/mcp_config_reference): `mcp_servers` with `transport: http`, client URLs `/mcp/<server>`, the `x-litellm-api-key` header, tool-name prefixing.
- [LiteLLM A2A agent gateway](https://docs.litellm.ai/docs/a2a): `agents:` with `agent_card_params` (v1.96+), `/a2a/{agent}` endpoint, card URL rewritten to the proxy, needs a2a-sdk >= 1.1.
- [LiteLLM Langfuse OTEL v2 migration](https://docs.litellm.ai/docs/observability/langfuse_to_otel_v2_migration) and [OpenTelemetry v2](https://docs.litellm.ai/docs/observability/opentelemetry_v2): `callbacks: ["langfuse_otel"]`, `LITELLM_OTEL_V2`, `LANGFUSE_OTEL_HOST`, `LITELLM_OTEL_LANGFUSE_SPAN_SCOPE`, metadata fields (`session_id`, `trace_name`, `tags`).
- [LiteLLM health endpoints](https://docs.litellm.ai/docs/proxy/health): unauthenticated `/health/liveliness` and `/health/readiness`.
- [LiteLLM Docker quick start](https://docs.litellm.ai/docs/proxy/docker_quick_start) and [releases](https://github.com/BerriAI/litellm/releases): image `ghcr.io/berriai/litellm:<tag>` (non-root since v1.111), master and salt keys, pinned tag.

## Agent memory

- [LangChain: memory concepts](https://docs.langchain.com/oss/python/concepts/memory): short-term vs long-term memory, writing memories in the hot path vs in the background.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) and [add memory](https://docs.langchain.com/oss/python/langgraph/add-memory): checkpointers and stores (`AsyncRedisSaver`, `AsyncPostgresStore`), `setup()`, semantic index.
- [Redis Iris](https://redis.io/iris/) and [Redis agent memory](https://redis.io/agent-memory/): managed offering; why it was not used.
- [redis/agent-memory-server](https://github.com/redis/agent-memory-server): open-source (Apache-2.0) but deprecated per its README; not used.
- [LiteLLM guardrails quick start](https://docs.litellm.ai/docs/proxy/guardrails/quick_start) and [content filter](https://docs.litellm.ai/docs/proxy/guardrails/litellm_content_filter): `guardrails:` schema, modes (`pre_call`, `post_call`, `post_mcp_call`), `default_on`, prebuilt patterns and categories with BLOCK / MASK. Per-key guardrails are Enterprise-only (confirmed by `premium_user_check("guardrails")` in the v1.113.2 image).
- [LiteLLM MCP guardrails](https://docs.litellm.ai/docs/mcp_guardrail): `pre_mcp_call` / `post_mcp_call`, a blocked MCP call returns a tool error by default (`mcp_block_behavior`).
- LiteLLM `v1.113.2` source in the image (`proxy/guardrails/guardrail_hooks/litellm_content_filter/content_filter.py`, `proxy/utils.py`): the content filter supports `pre_mcp_call` and scans `mcp_arguments`; a `pre_call` guardrail is not run for MCP calls (the event becomes `pre_mcp_call`). This is the basis for the `mcp-args-secrets` guardrail. Pattern names were checked against `patterns.json` in the same image.
- [LiteLLM PII masking (Presidio)](https://docs.litellm.ai/docs/proxy/guardrails/pii_masking_v2): the `presidio` guardrail, `pii_entities_config` (BLOCK / MASK), score thresholds, `logging_only` mode.
- [LiteLLM custom guardrail](https://docs.litellm.ai/docs/proxy/guardrails/custom_guardrail), [`apply_guardrail`](https://docs.litellm.ai/docs/apply_guardrail) and [guardrail policies](https://docs.litellm.ai/docs/proxy/guardrail_policies): subclassing `CustomGuardrail`, the modes, and `/guardrails/apply_guardrail` for testing.
- [LiteLLM OpenAI moderation guardrail](https://docs.litellm.ai/docs/proxy/guardrails/openai_moderation): `guardrail: openai_moderation`, `omni-moderation-latest`.
- [Microsoft Presidio supported entities](https://microsoft.github.io/presidio/supported_entities/): entity names and which recognizers are checksum-validated.
- [LiteLLM virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys), [budgets](https://docs.litellm.ai/docs/proxy/budgets), [rate limits](https://docs.litellm.ai/docs/proxy/rate_limits) and [MCP access control](https://docs.litellm.ai/docs/mcp_control): `/key/generate` and `/key/update` with `models`, `rpm_limit`, `tpm_limit`, `max_budget`, `budget_duration`, `object_permission` (`mcp_servers`, `agents`), special values `no-default-models` / `no-mcp-servers`.
- [LiteLLM caching](https://docs.litellm.ai/docs/proxy/caching): cache types, for the future LLM response caching.

## AI provenance and content marking

- [Kirchenbauer et al., A Watermark for Large Language Models](https://arxiv.org/abs/2301.10226) and [Hugging Face: SynthID Text](https://huggingface.co/blog/synthid-text): statistical text watermarks need logits or sampling control, so they do not fit a hosted model behind LiteLLM.
- [NIST AI 100-4: Reducing Risks Posed by Synthetic Content](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-4.pdf): the layered approach (disclosure, provenance metadata, watermarking) used here.
- [EU AI Act, Article 50](https://artificialintelligenceact.eu/article/50/) and the [EU Code of Practice on marking and labelling AI-generated content](https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content): the transparency duties behind the disclosure and signed record. Provider versus deployer role is an open legal question.
- [IPTC digital source type vocabulary](https://cv.iptc.org/newscodes/digitalsourcetype/): `trainedAlgorithmicMedia`, used in the record and in PDF / DOCX metadata.
- [C2PA specification 2.2](https://spec.c2pa.org/specifications/specifications/2.2/specs/C2PA_Specification.html): signed content manifests; future work, not implemented.

## Security guidance

- [OWASP Top 10 for LLM Applications 2025](https://genai.owasp.org/llm-top-10/): prompt injection, sensitive information disclosure and system prompt leakage, which the guardrails and the canary address.
- [NIST AI 600-1: Generative AI Profile](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf): risk categories for generative AI (information security, harmful content, data privacy).

Note: the provenance and security sources above were not fetched while writing this section (the links were supplied with the design brief); read them before relying on details such as article numbers.

## Langfuse (self-hosted)

- [Docker Compose deployment](https://langfuse.com/self-hosting/deployment/docker-compose) and its [`docker-compose.yml`](https://github.com/langfuse/langfuse/blob/main/docker-compose.yml): v4 images, required env vars for web and worker, Redis `noeviction`, ClickHouse version, single-node limits.
- [Headless initialization](https://langfuse.com/self-hosting/administration/headless-initialization): `LANGFUSE_INIT_ORG_*`, `_PROJECT_*` (keys `pk-lf-`/`sk-lf-`), `_USER_*`; values unquoted in compose.
- [Blob storage](https://langfuse.com/self-hosting/deployment/infrastructure/blobstorage): SeaweedFS officially supported (`-s3.config` required for auth), event/media/batch-export S3 variables, path-style addressing.
- [langfuse-docs PR #3911](https://github.com/langfuse/langfuse-docs/pull/3911): SeaweedFS documented as first-class and the Helm chart default.
- [MinIO archived: self-hosted alternatives](https://pinggy.io/blog/minio_archived_self_hosted_s3_alternatives/): why not MinIO (repo archived April 2026). Seen in search results only.
- [Langfuse LangChain / LangGraph integration](https://langfuse.com/integrations/frameworks/langchain) and [link prompts to traces](https://langfuse.com/docs/prompt-management/features/link-to-traces): `CallbackHandler`, `langfuse_prompt` metadata. Seen in search results only; behaviour confirmed in the installed SDK.

Notes: the Langfuse SDK details (v5: `propagate_attributes`, `start_as_current_observation`, the handler's prompt-linking rules, the v4 `observations` read API) were checked against the installed `langfuse` 5.3.0 package. SeaweedFS's `/healthz`, LiteLLM's agent-card rewrite, MCP prefixing and OTEL export were confirmed against running containers. The LiteLLM and Langfuse doc pages were read through a fetch agent; some were truncated.

## Streamlit (demo frontend)

- Streamlit's agent reference docs, bundled in the `streamlit` 1.68 package (`streamlit/.agents/skills/developing-with-streamlit/references/`: `chat-ui.md`, `multipage-apps.md`, `testing.md`). They cover chat elements with `st.status` step timelines, `st.navigation` with `app_pages/`, and `AppTest` for offline UI tests. Online versions: [Streamlit API reference](https://docs.streamlit.io/develop/api-reference) and [App testing](https://docs.streamlit.io/develop/concepts/app-testing).

## SonarQube (local code quality)

- [Importing external issues: external analyzer reports](https://docs.sonarsource.com/sonarqube-server/10.8/analyzing-source-code/importing-external-issues/external-analyzer-reports): `sonar.python.ruff.reportPaths` imports Ruff reports. Seen in search results only.
- [to-be-continuous python template, Ruff JSON for SonarQube](https://gitlab.com/to-be-continuous/python/commit/81e711d2cd6e23014c0eaef2ec098fe69b711885): `ruff check --exit-zero --output-format json` feeds `sonar.python.ruff.reportPaths`. Seen in search results only.
- [Docker Hub `sonarqube` tags](https://hub.docker.com/_/sonarqube) and [`sonarsource/sonar-scanner-cli` tags](https://hub.docker.com/r/sonarsource/sonar-scanner-cli): the pinned `26.12.0.136340-community` and `12.5` (read through the Docker Hub tags API).

Notes: the image has `curl` but not `wget` (healthcheck). Elasticsearch runs with `-Dnode.store.allow_mmap=false` instead of the `vm.max_map_count` sysctl. Coverage with relative paths and Ruff with paths rewritten to relative were checked against a throwaway SonarQube on Docker Desktop.
