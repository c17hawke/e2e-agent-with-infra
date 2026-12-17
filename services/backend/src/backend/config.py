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

DEFAULT_AGENT_SERVICE_URL = "http://agent-service:9999"


@dataclass(frozen=True)
class Settings:
    agent_service_url: str
    agent_service_api_key: str | None
    cors_origins: list[str]
    request_timeout: float
    default_tenant_id: str = "dev"
    default_user_id: str = "anonymous"
    # Shared with the auth proxy. Set: identity headers count only with a matching
    # X-Proxy-Secret, and requests without it get 401. Unset (dev): headers are trusted as is.
    trusted_proxy_secret: str | None = None
    # Base64 of the agent's raw 32-byte Ed25519 public key, to verify signed provenance records
    # (/export). Unset: signed records are exported with verification "no_key".
    provenance_public_key: str | None = None


def get_settings() -> Settings:
    origins = os.getenv("CORS_ORIGINS", "")
    return Settings(
        agent_service_url=os.getenv("AGENT_SERVICE_URL", "").strip() or DEFAULT_AGENT_SERVICE_URL,
        # LiteLLM key when AGENT_SERVICE_URL is the LiteLLM A2A gateway (/a2a/<agent>).
        agent_service_api_key=os.getenv("AGENT_SERVICE_API_KEY", "").strip() or None,
        cors_origins=[o.strip() for o in origins.split(",") if o.strip()],
        request_timeout=float(os.getenv("AGENT_TIMEOUT_SECONDS", "120")),
        default_tenant_id=os.getenv("DEFAULT_TENANT_ID", "").strip() or "dev",
        default_user_id=os.getenv("DEFAULT_USER_ID", "").strip() or "anonymous",
        trusted_proxy_secret=os.getenv("TRUSTED_PROXY_SECRET", "").strip() or None,
        provenance_public_key=os.getenv("PROVENANCE_PUBLIC_KEY", "").strip() or None,
    )
