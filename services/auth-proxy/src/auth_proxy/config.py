"""Runtime configuration from environment variables (and the repo-root `.env` if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Local runs: load the repo-root `.env` (found by walking up from this file). In a container there
# is none, and real environment variables always win (override=False).
for _parent in Path(__file__).resolve().parents:
    if (_parent / ".env").is_file():
        load_dotenv(_parent / ".env", override=False)
        break

DEFAULT_UPSTREAM_URL = "http://backend:8000"


def _env(name: str) -> str | None:
    return os.getenv(name, "").strip() or None


@dataclass(frozen=True)
class Settings:
    upstream_url: str = DEFAULT_UPSTREAM_URL
    # Token verification: JWKS (a real IdP, RS256/ES256) wins over the shared HS256 secret (dev).
    jwt_secret: str | None = None
    jwks_url: str | None = None
    audience: str | None = None
    issuer: str | None = None
    tenant_claim: str = "tenant_id"
    user_claim: str = "sub"
    # Tenant for tokens without the tenant claim; unset = such tokens are refused.
    default_tenant: str | None = None
    leeway_seconds: int = 30
    # Sent to the backend as X-Proxy-Secret (the backend's TRUSTED_PROXY_SECRET).
    trusted_proxy_secret: str | None = None
    cors_origins: tuple[str, ...] = ()
    request_timeout: float = 130.0  # a little above the backend's own agent timeout (120 s)

    @property
    def auth_configured(self) -> bool:
        return bool(self.jwks_url or self.jwt_secret)


def get_settings() -> Settings:
    origins = os.getenv("CORS_ORIGINS", "")
    return Settings(
        upstream_url=_env("UPSTREAM_URL") or DEFAULT_UPSTREAM_URL,
        jwt_secret=_env("AUTH_JWT_SECRET"),
        jwks_url=_env("AUTH_JWKS_URL"),
        audience=_env("AUTH_JWT_AUDIENCE"),
        issuer=_env("AUTH_JWT_ISSUER"),
        tenant_claim=_env("AUTH_TENANT_CLAIM") or "tenant_id",
        user_claim=_env("AUTH_USER_CLAIM") or "sub",
        default_tenant=_env("AUTH_DEFAULT_TENANT"),
        trusted_proxy_secret=_env("TRUSTED_PROXY_SECRET"),
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        request_timeout=float(_env("UPSTREAM_TIMEOUT_SECONDS") or 130),
    )
