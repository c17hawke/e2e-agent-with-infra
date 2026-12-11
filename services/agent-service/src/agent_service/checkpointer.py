"""Short-term (conversation) memory: the LangGraph checkpointer, chosen by configuration.

- ``CHECKPOINT_BACKEND=memory`` (default): ``InMemorySaver``. Local runs and tests; lost on
  restart and not shared between replicas.
- ``CHECKPOINT_BACKEND=redis``: ``AsyncRedisSaver`` on a Redis 8 (JSON + Query Engine), with
  ``CHECKPOINT_TTL_MINUTES`` expiry refreshed on every read, so idle threads clean themselves up.

The agent only depends on ``BaseCheckpointSaver``; swapping the backend is configuration.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from agent_service.config import MemorySettings, get_memory_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def open_checkpointer(
    settings: MemorySettings | None = None,
) -> AsyncIterator[BaseCheckpointSaver]:
    settings = settings or get_memory_settings()
    if settings.checkpoint_backend == "memory":
        yield InMemorySaver()
        return

    from langgraph.checkpoint.redis.aio import AsyncRedisSaver

    ttl = None
    if settings.checkpoint_ttl_minutes > 0:
        ttl = {"default_ttl": settings.checkpoint_ttl_minutes, "refresh_on_read": True}
    async with AsyncRedisSaver.from_conn_string(settings.redis_url, ttl=ttl) as saver:
        await saver.asetup()  # creates the search indexes (idempotent)
        logger.info("Conversation memory: Redis (ttl=%s min)", settings.checkpoint_ttl_minutes)
        yield saver
