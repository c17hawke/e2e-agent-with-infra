"""Runtime configuration from environment variables (and the repo-root `.env` if present)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Local runs: load the repo-root `.env` (found by walking up from this file). In a container there
# is none, and real environment variables always win (override=False).
for _parent in Path(__file__).resolve().parents:
    if (_parent / ".env").is_file():
        load_dotenv(_parent / ".env", override=False)
        break


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing."""


def get_tavily_api_key() -> str:
    value = os.getenv("TAVILY_API_KEY", "").strip()
    if not value or value.startswith("<"):
        raise ConfigError(
            "Environment variable TAVILY_API_KEY is not set. "
            "Copy .env.example to .env and fill it in."
        )
    return value
