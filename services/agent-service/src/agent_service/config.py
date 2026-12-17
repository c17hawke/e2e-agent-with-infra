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

DEFAULT_LITELLM_BASE_URL = "http://litellm:4000"
# Model aliases defined in infra/litellm/config.yaml (the gateway maps them to real providers).
DEFAULT_ORCHESTRATOR_MODEL = "orchestrator-llm"
DEFAULT_WORKER_MODEL = "worker-llm"
# MCP server names registered in infra/litellm/config.yaml (`mcp_servers:`).
KNOWLEDGE_MCP_SERVER = "knowledge_mcp"
WEB_SEARCH_MCP_SERVER = "web_search_mcp"
MEMORY_MCP_SERVER = "memory_mcp"

DEFAULT_TENANT_ID = "dev"
ANONYMOUS_USER_ID = "anonymous"  # no long-term memory for this user
DEFAULT_CHECKPOINT_TTL_MINUTES = 7 * 24 * 60


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing."""


def _env(name: str) -> str:
    value = os.getenv(name, "").strip()
    return "" if value.startswith("<") else value  # "<placeholder>" from .env.example = unset


def _require(name: str) -> str:
    value = _env(name)
    if not value:
        raise ConfigError(
            f"Environment variable {name} is not set. Copy .env.example to .env and fill it in."
        )
    return value


@dataclass(frozen=True)
class Settings:
    litellm_base_url: str
    litellm_api_key: str
    orchestrator_model: str
    worker_model: str
    knowledge_mcp_url: str
    web_search_mcp_url: str
    memory_mcp_url: str

    @property
    def mcp_headers(self) -> dict[str, str]:
        """Auth headers for MCP servers reached through the LiteLLM gateway."""
        return {"x-litellm-api-key": f"Bearer {self.litellm_api_key}"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    base = (_env("LITELLM_BASE_URL") or DEFAULT_LITELLM_BASE_URL).rstrip("/")
    return Settings(
        litellm_base_url=base,
        litellm_api_key=_require("LITELLM_API_KEY"),
        orchestrator_model=_env("ORCHESTRATOR_MODEL") or DEFAULT_ORCHESTRATOR_MODEL,
        worker_model=_env("WORKER_MODEL") or DEFAULT_WORKER_MODEL,
        knowledge_mcp_url=_env("KNOWLEDGE_MCP_URL") or f"{base}/mcp/{KNOWLEDGE_MCP_SERVER}",
        web_search_mcp_url=_env("WEB_SEARCH_MCP_URL") or f"{base}/mcp/{WEB_SEARCH_MCP_SERVER}",
        memory_mcp_url=_env("MEMORY_MCP_URL") or f"{base}/mcp/{MEMORY_MCP_SERVER}",
    )


@dataclass(frozen=True)
class MemorySettings:
    """Conversation (short-term) and long-term memory. None of these need LiteLLM keys."""

    checkpoint_backend: str  # "memory" (in-process, default) or "redis"
    redis_url: str
    checkpoint_ttl_minutes: int  # idle threads expire after this; 0 = never
    long_term_enabled: bool  # recall/remember through memory-mcp
    default_tenant_id: str
    default_user_id: str


def get_memory_settings() -> MemorySettings:
    backend = (_env("CHECKPOINT_BACKEND") or "memory").lower()
    if backend not in {"memory", "redis"}:
        raise ConfigError(f"CHECKPOINT_BACKEND must be 'memory' or 'redis', not {backend!r}")
    redis_url = _env("AGENT_REDIS_URL")
    if backend == "redis" and not redis_url:
        raise ConfigError("CHECKPOINT_BACKEND=redis needs AGENT_REDIS_URL.")
    return MemorySettings(
        checkpoint_backend=backend,
        redis_url=redis_url,
        checkpoint_ttl_minutes=int(
            _env("CHECKPOINT_TTL_MINUTES") or DEFAULT_CHECKPOINT_TTL_MINUTES
        ),
        long_term_enabled=(_env("MEMORY_ENABLED") or "true").lower() in {"1", "true", "yes"},
        default_tenant_id=_env("DEFAULT_TENANT_ID") or DEFAULT_TENANT_ID,
        default_user_id=_env("DEFAULT_USER_ID") or ANONYMOUS_USER_ID,
    )


def get_prompt_canary() -> str:
    """``PROMPT_CANARY``: a secret token appended to every system prompt ("" = off).

    The LiteLLM gateway blocks any model output that contains it, which catches system-prompt
    leaks. Read on every call (not cached), so it can change without a restart.
    """
    return _env("PROMPT_CANARY")


@dataclass(frozen=True)
class LangfuseSettings:
    public_key: str
    secret_key: str
    base_url: str
    environment: str


def get_langfuse_settings() -> LangfuseSettings | None:
    """Langfuse is optional: ``None`` when its keys are unset (tracing and prompts fall back)."""
    public_key, secret_key = _env("LANGFUSE_PUBLIC_KEY"), _env("LANGFUSE_SECRET_KEY")
    if not (public_key and secret_key):
        return None
    return LangfuseSettings(
        public_key=public_key,
        secret_key=secret_key,
        base_url=_env("LANGFUSE_BASE_URL") or "http://langfuse-web:3000",
        environment=_env("LANGFUSE_TRACING_ENVIRONMENT") or "development",
    )
