"""Runtime configuration loaded from environment variables (and `.env` if present).

See `.env.example` for the full list of supported variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"

COLLECTION_NAME = "nimbus_docs"
DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/vectordb"

# OpenAI embedding model (1536-dim), called over the API: no local model, no GPU/torch.
# Changing it changes the vector space: re-run `uv run ingest` afterwards.
EMBEDDING_MODEL = "text-embedding-3-small"

# Loads variables from the project's .env into os.environ (never overrides existing env vars).
load_dotenv(PROJECT_ROOT / ".env", override=False)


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
    groq_api_key: str
    orchestrator_model: str
    worker_model: str
    tavily_api_key: str
    openai_api_key: str
    database_url: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        groq_api_key=_require("GROQ_API_KEY"),
        orchestrator_model=_require("GROQ_MODEL_01"),
        worker_model=_require("GROQ_MODEL_02"),
        tavily_api_key=_require("TAVILY_API_KEY"),
        openai_api_key=_require("OPENAI_API_KEY"),
        database_url=os.getenv("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL,
    )
