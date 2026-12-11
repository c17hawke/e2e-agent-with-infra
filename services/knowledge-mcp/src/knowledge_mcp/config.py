"""Runtime configuration from environment variables (and the repo-root `.env` if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

SERVICE_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = SERVICE_ROOT / "data"

COLLECTION_NAME = "nimbus_docs"
DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/vectordb"

# Embedding model (1536-dim), served by the LiteLLM gateway under this name (it maps it to
# openai/text-embedding-3-small). Changing it changes the vector space: re-run ingest afterwards.
EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_LITELLM_BASE_URL = "http://litellm:4000"

# Local runs: load the repo-root `.env` (found by walking up from this file). In a container there
# is none, and real environment variables always win (override=False).
for _parent in Path(__file__).resolve().parents:
    if (_parent / ".env").is_file():
        load_dotenv(_parent / ".env", override=False)
        break


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing."""


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("<"):
        raise ConfigError(
            f"Environment variable {name} is not set. Copy .env.example to .env and fill it in."
        )
    return value


@dataclass(frozen=True)
class Settings:
    litellm_base_url: str
    litellm_api_key: str
    database_url: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        litellm_base_url=(
            os.getenv("LITELLM_BASE_URL", "").strip() or DEFAULT_LITELLM_BASE_URL
        ).rstrip("/"),
        litellm_api_key=_require("LITELLM_API_KEY"),
        database_url=os.getenv("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL,
    )
