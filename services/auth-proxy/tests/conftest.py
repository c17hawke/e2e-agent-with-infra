"""Tests never depend on the developer's root .env (loaded by auth_proxy.config at import)."""

import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "AUTH_JWT_SECRET",
        "AUTH_JWKS_URL",
        "AUTH_JWT_AUDIENCE",
        "AUTH_JWT_ISSUER",
        "AUTH_TENANT_CLAIM",
        "AUTH_USER_CLAIM",
        "AUTH_DEFAULT_TENANT",
        "TRUSTED_PROXY_SECRET",
        "UPSTREAM_URL",
    ):
        monkeypatch.delenv(name, raising=False)
