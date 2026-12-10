"""Runtime configuration from environment variables (and the repo-root `.env` if present).

See `.env.example` at the repo root for the full list of supported variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Local runs: load the repo-root `.env` (found by walking up from this file). In a container there
# is none, and real environment variables always win (override=False).
for _parent in Path(__file__).resolve().parents:
    if (_parent / ".env").is_file():
        load_dotenv(_parent / ".env", override=False)
        break

DEFAULT_KNOWLEDGE_MCP_URL = "http://knowledge-mcp:8000/mcp"
DEFAULT_WEB_SEARCH_MCP_URL = "http://web-search-mcp:8000/mcp"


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
    knowledge_mcp_url: str
    web_search_mcp_url: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        groq_api_key=_require("GROQ_API_KEY"),
        orchestrator_model=_require("GROQ_MODEL_01"),
        worker_model=_require("GROQ_MODEL_02"),
        knowledge_mcp_url=os.getenv("KNOWLEDGE_MCP_URL", "").strip() or DEFAULT_KNOWLEDGE_MCP_URL,
        web_search_mcp_url=os.getenv("WEB_SEARCH_MCP_URL", "").strip()
        or DEFAULT_WEB_SEARCH_MCP_URL,
    )
