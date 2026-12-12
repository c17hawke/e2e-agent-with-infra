"""Tests never depend on the developer's root .env (loaded by backend.config at import)."""

import pytest


@pytest.fixture(autouse=True)
def _clean_identity_env(monkeypatch):
    for name in ("TRUSTED_PROXY_SECRET", "DEFAULT_TENANT_ID", "DEFAULT_USER_ID"):
        monkeypatch.delenv(name, raising=False)
