"""Chat model and embedding factories (OpenRouter via its OpenAI-compatible API)."""

from __future__ import annotations

import re
from typing import Literal

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from e2e_agent.config import OPENROUTER_BASE_URL, get_settings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def get_chat_model(role: Literal["orchestrator", "worker"] = "worker", **kwargs) -> ChatOpenAI:
    """Return a chat model.

    - ``orchestrator`` -> OPENROUTER_MODEL_01
    - ``worker`` (RAG / web sub-agents) -> OPENROUTER_MODEL_02
    """
    s = get_settings()
    model = s.orchestrator_model if role == "orchestrator" else s.worker_model
    return ChatOpenAI(
        model=model,
        api_key=s.openrouter_api_key,
        base_url=OPENROUTER_BASE_URL,
        temperature=kwargs.pop("temperature", 0),
        # Without a cap OpenRouter reserves the model's full max output (e.g. 65k tokens)
        # against your credit balance, which can fail with HTTP 402.
        max_tokens=kwargs.pop("max_tokens", 2048),
        **kwargs,
    )


def get_embeddings() -> OpenAIEmbeddings:
    """Embeddings served by OpenRouter (OPENROUTER_EMB_MODEL)."""
    s = get_settings()
    return OpenAIEmbeddings(
        model=s.embedding_model,
        api_key=s.openrouter_api_key,
        base_url=OPENROUTER_BASE_URL,
        # Non-OpenAI model: send raw strings, don't pre-tokenize with tiktoken.
        check_embedding_ctx_length=False,
    )


def message_text(message) -> str:
    """Extract plain text from a message, dropping any inline <think> blocks."""
    return _THINK_RE.sub("", str(message.text)).strip()
