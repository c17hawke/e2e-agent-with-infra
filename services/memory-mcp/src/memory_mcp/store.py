"""Postgres-backed LangGraph store (semantic index over pgvector); created only at server start."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from langgraph.store.base import BaseStore
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from memory_mcp.config import EMBEDDING_DIMS, get_settings


def admin_url(database_url: str) -> str:
    """Conninfo for the same server's maintenance database (``postgres``)."""
    return make_conninfo(database_url, dbname="postgres")


def database_name(database_url: str) -> str:
    """The database name in a conninfo / URL."""
    name = conninfo_to_dict(database_url).get("dbname")
    if not name:
        raise ValueError("MEMORY_DATABASE_URL must name a database.")
    return str(name)


def _ensure_database_sync(database_url: str) -> None:
    name = database_name(database_url)
    with psycopg.connect(admin_url(database_url), autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")


async def ensure_database(database_url: str) -> None:
    """Create the memory database and the ``vector`` extension if they are missing."""
    await asyncio.to_thread(_ensure_database_sync, database_url)


@asynccontextmanager
async def open_store() -> AsyncIterator[BaseStore]:
    """Open the production store: pgvector semantic index over ``content``, optional TTL."""
    from memory_mcp.embeddings import get_embeddings

    s = get_settings()
    await ensure_database(s.database_url)
    ttl = None
    if s.ttl_days:
        # default_ttl is in minutes; reading a memory renews it.
        ttl = {"default_ttl": s.ttl_days * 24 * 60, "refresh_on_read": True}
    index = {"dims": EMBEDDING_DIMS, "embed": get_embeddings(), "fields": ["content"]}
    async with AsyncPostgresStore.from_conn_string(s.database_url, index=index, ttl=ttl) as store:
        await store.setup()
        if ttl:
            await store.start_ttl_sweeper()  # deletes expired memories in the background
        try:
            yield store
        finally:
            if ttl:
                await store.stop_ttl_sweeper()
