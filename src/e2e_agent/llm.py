"""Chat model (Groq) and embedding (local sentence-transformers) factories."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Literal

from langchain_groq import ChatGroq
from langchain_huggingface import HuggingFaceEmbeddings

from e2e_agent.config import EMBEDDING_MODEL, get_settings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)

# Windows without Developer Mode can't create symlinks in the HF cache; that's fine, just noisy.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def get_chat_model(role: Literal["orchestrator", "worker"] = "worker", **kwargs) -> ChatGroq:
    """Return a Groq chat model.

    - ``orchestrator`` -> GROQ_MODEL_01
    - ``worker`` (RAG / web sub-agents) -> GROQ_MODEL_02
    """
    s = get_settings()
    model = s.orchestrator_model if role == "orchestrator" else s.worker_model
    return ChatGroq(
        model=model,
        api_key=s.groq_api_key,
        temperature=kwargs.pop("temperature", 0),
        max_tokens=kwargs.pop("max_tokens", 2048),
        **kwargs,
    )


@lru_cache(maxsize=1)
def get_embeddings() -> HuggingFaceEmbeddings:
    """Local sentence-transformers embeddings (cached: the model loads once per process)."""
    return HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        encode_kwargs={"normalize_embeddings": True},
    )


def message_text(message) -> str:
    """Extract plain text from a message, dropping any inline <think> blocks."""
    return _THINK_RE.sub("", str(message.text)).strip()
