"""OpenAI embeddings client (cached: one client per process)."""

from __future__ import annotations

from functools import lru_cache

from langchain_openai import OpenAIEmbeddings

from knowledge_mcp.config import EMBEDDING_MODEL, get_settings


@lru_cache(maxsize=1)
def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(model=EMBEDDING_MODEL, api_key=get_settings().openai_api_key)
