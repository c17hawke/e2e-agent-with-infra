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


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


@dataclass(frozen=True)
class Settings:
    # Server-side addresses (the Streamlit process calls these).
    backend_url: str
    litellm_base_url: str
    litellm_api_key: str | None
    agent_name: str
    request_timeout: float
    # Browser-side links shown in the sidebar.
    backend_public_url: str
    langfuse_url: str
    litellm_ui_url: str


def get_settings() -> Settings:
    litellm = _env("LITELLM_BASE_URL", "http://localhost:4000").rstrip("/")
    backend = _env("BACKEND_URL", "http://localhost:8080").rstrip("/")
    return Settings(
        backend_url=backend,
        litellm_base_url=litellm,
        # The frontend's own gateway key; local runs fall back to the shared LITELLM_API_KEY.
        litellm_api_key=_env("FRONTEND_LITELLM_API_KEY") or _env("LITELLM_API_KEY") or None,
        agent_name=_env("AGENT_NAME", "nimbus-assistant"),
        request_timeout=float(_env("FRONTEND_TIMEOUT_SECONDS", "150")),
        backend_public_url=_env("BACKEND_PUBLIC_URL", "http://localhost:8080").rstrip("/"),
        langfuse_url=_env("LANGFUSE_URL", "http://localhost:3000").rstrip("/"),
        litellm_ui_url=_env("LITELLM_UI_URL", "http://localhost:4000/ui").rstrip("/"),
    )
