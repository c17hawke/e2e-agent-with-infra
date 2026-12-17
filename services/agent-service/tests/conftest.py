"""Keep tests offline: never reach Langfuse or memory-mcp, and use in-process conversation
memory, even when the repo-root .env sets their keys/URLs. No prompt canary or provenance
key either, unless a test sets one."""

from __future__ import annotations

import pytest

from agent_service import tracing


@pytest.fixture(autouse=True)
def _no_langfuse(monkeypatch):
    monkeypatch.setattr(tracing, "get_langfuse", lambda: None)


@pytest.fixture(autouse=True)
def _offline_memory(monkeypatch):
    monkeypatch.setenv("MEMORY_ENABLED", "false")  # tests inject a fake memory client instead
    monkeypatch.setenv("CHECKPOINT_BACKEND", "memory")
    for name in (
        "DEFAULT_TENANT_ID",
        "DEFAULT_USER_ID",
        "PROMPT_CANARY",
        "PROVENANCE_SIGNING_KEY",
        "PROVENANCE_KEY_ID",
    ):
        monkeypatch.delenv(name, raising=False)
