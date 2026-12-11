"""Keep tests offline: never reach Langfuse, even when the repo-root .env has its keys."""

from __future__ import annotations

import pytest

from agent_service import tracing


@pytest.fixture(autouse=True)
def _no_langfuse(monkeypatch):
    monkeypatch.setattr(tracing, "get_langfuse", lambda: None)
