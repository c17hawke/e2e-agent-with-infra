"""Chat models served by the LiteLLM gateway (OpenAI-compatible API), plus message helpers."""

from __future__ import annotations

import re
from typing import Any, Literal

from langchain_openai import ChatOpenAI

from agent_service.config import get_settings
from agent_service.tracing import gateway_metadata

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class GatewayChatModel(ChatOpenAI):
    """``ChatOpenAI`` that tags each request with the current run's Langfuse metadata.

    LiteLLM reads ``metadata`` from the request body and forwards ``session_id``, ``trace_name``,
    ``tags`` and ``trace_user_id`` to its Langfuse callback.
    """

    def _get_request_payload(self, input_: Any, *, stop: list[str] | None = None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        meta = gateway_metadata()
        if meta:
            extra = dict(payload.get("extra_body") or {})
            extra["metadata"] = {**(extra.get("metadata") or {}), **meta}
            payload["extra_body"] = extra
        return payload


def get_chat_model(
    role: Literal["orchestrator", "worker"] = "worker", **kwargs
) -> GatewayChatModel:
    """Return a chat model behind the LiteLLM gateway.

    - ``orchestrator`` -> ORCHESTRATOR_MODEL (gateway alias, default ``orchestrator-llm``)
    - ``worker`` (RAG / web sub-agents) -> WORKER_MODEL (default ``worker-llm``)
    """
    s = get_settings()
    return GatewayChatModel(
        model=s.orchestrator_model if role == "orchestrator" else s.worker_model,
        base_url=f"{s.litellm_base_url}/v1",
        api_key=s.litellm_api_key,
        temperature=kwargs.pop("temperature", 0),
        max_tokens=kwargs.pop("max_tokens", 2048),
        # Retries / fallbacks live in the gateway (router_settings); one client retry is enough.
        max_retries=kwargs.pop("max_retries", 1),
        **kwargs,
    )


def message_text(message) -> str:
    """Extract plain text from a message, dropping any inline <think> blocks."""
    return _THINK_RE.sub("", str(message.text)).strip()
