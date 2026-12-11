---
name: update-hld
description: Use after any major change to infrastructure, architecture or code flow (new or removed service, agent, container, port, env var, protocol, data store, or a changed request flow) to bring docs/HLD.md, its Mermaid diagrams, docs/specs.md, docs/risk.md, docs/reference.md and, if needed, README.md and docs/setup.md back in line with the code. Skip for small fixes, refactors without behaviour change, and test-only edits.
---

# Update the HLD after a major change

`docs/HLD.md` is the short, current-state design doc. It must match the code, so update it in the same task as the change. `docs/specs.md` holds the exact contracts and a change log; `docs/risk.md` lists risks.

## When this applies

Run it if the change touches any of:
- services, containers, ports, volumes (root `docker-compose.yml`, `services/compose.yml`, `infra/*/compose.yml`, each `services/*/Dockerfile`)
- agents, tools or the routing between them (`services/agent-service/src/agent_service/agents/`)
- the A2A surface, MCP tools, backend endpoints or any new protocol or API
- data stores, checkpointers, embedding model, ingest flow
- env vars (`.env.example`, `infra/*/.env.example`) or external services (Groq, Tavily, and so on)
- a known limit or decision listed in the HLD (for example auth, replicas, state storage)

## Steps

1. Read `docs/HLD.md` and the diff (`git diff`, plus new files). Never read any `.env`.
2. Update, keeping each section short:
   - **System context** diagram: add, remove or rename boxes and arrows. Mark planned items as planned.
   - **Components** table: one row per component, with its file path.
   - **Request flow** sequence diagram: only if the call order changed.
   - **Deployment**: services, ports, env overrides.
   - **Decisions and limits**: add new trade-offs, delete ones that no longer hold.
3. Check every Mermaid block still parses: valid `flowchart` / `sequenceDiagram` syntax, quoted labels that contain punctuation, no stale node names.
4. `docs/specs.md`: update the services, env vars, contracts and decisions sections that changed, and add a dated line to the change log. Also update its **Service internals** diagrams, **Data**, **Deployment and start order** and **Rebuild guide** if they changed. `docs/risk.md`: add new risks, update status, or mark resolved ones. `ROADMAP.md`: tick finished items, add new planned ones, and keep open items in step with `risk.md`.
5. `docs/reference.md`: add each external source you relied on (title, link, one line on what it supports). Remove sources that no longer apply. Only use sources you actually read.
6. `README.md`: update only what the change affects (architecture bullets or diagram, project layout, env var table, setup commands). Keep it a summary and link to `docs/HLD.md` instead of repeating it.
7. `docs/setup.md` and `CLAUDE.md`: keep in step when setup steps, env vars, infra or commands changed (this is a project rule).
8. Report which files you updated and anything in the HLD you could not verify.

## Rules

- Describe what exists now. Do not document plans as done.
- Keep the HLD under about 120 lines. Move detail to setup.md or code comments.
- No secrets, keys or personal data in any doc.
