"""Chat model (Groq) factory and message helpers."""

from __future__ import annotations

import re
from typing import Literal

from langchain_groq import ChatGroq

from agent_service.config import get_settings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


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


def message_text(message) -> str:
    """Extract plain text from a message, dropping any inline <think> blocks."""
    return _THINK_RE.sub("", str(message.text)).strip()
