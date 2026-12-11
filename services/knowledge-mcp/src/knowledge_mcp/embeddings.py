"""Embeddings through the LiteLLM gateway (OpenAI-compatible API; one client per process)."""

from __future__ import annotations

from functools import lru_cache

from langchain_openai import OpenAIEmbeddings

from knowledge_mcp.config import EMBEDDING_MODEL, get_settings


@lru_cache(maxsize=1)
def get_embeddings() -> OpenAIEmbeddings:
    s = get_settings()
    return OpenAIEmbeddings(
        model=EMBEDDING_MODEL,
        base_url=f"{s.litellm_base_url}/v1",
        api_key=s.litellm_api_key,
        # Send raw strings, not tiktoken ids: the gateway may route to a non-OpenAI model.
        check_embedding_ctx_length=False,
    )
