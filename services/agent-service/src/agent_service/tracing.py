"""Langfuse tracing (optional: everything is a no-op when the Langfuse keys are unset).

One agent run = one Langfuse trace:
- a root ``agent`` observation named ``nimbus-assistant`` holds the question (input) and the
  final answer (output); session_id = the A2A context id, so a conversation is one session;
- the Langfuse LangChain ``CallbackHandler`` nests every graph node, tool call and LLM
  generation under it;
- ``gateway_metadata()`` hands the same session id to the LiteLLM gateway (see ``llm.py``), so
  the gateway's own generations (with cost) show up in the same Langfuse session.

Tracing must never break a request: setup errors are logged and the run continues untraced.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from agent_service.config import get_langfuse_settings

logger = logging.getLogger(__name__)

TRACE_NAME = "nimbus-assistant"
GATEWAY_TRACE_NAME = "litellm-gateway"

_gateway_metadata: ContextVar[dict[str, Any] | None] = ContextVar("gateway_metadata", default=None)


def gateway_metadata() -> dict[str, Any] | None:
    """Langfuse metadata for LiteLLM requests made inside the current run (or ``None``)."""
    return _gateway_metadata.get()


@lru_cache(maxsize=1)
def get_langfuse():
    """The process-wide Langfuse client, or ``None`` when Langfuse is not configured."""
    settings = get_langfuse_settings()
    if settings is None:
        return None
    from langfuse import Langfuse

    return Langfuse(
        public_key=settings.public_key,
        secret_key=settings.secret_key,
        base_url=settings.base_url,
        environment=settings.environment,
    )


def _make_handler(langfuse) -> Any:
    from langfuse.langchain import CallbackHandler

    settings = get_langfuse_settings()
    return CallbackHandler(public_key=settings.public_key if settings else None)


@dataclass
class RunTrace:
    """Handle for one traced run: pass ``callbacks`` to the graph, then ``set_output``."""

    callbacks: list[Any] = field(default_factory=list)
    observation: Any = None

    def set_output(self, output: str) -> None:
        if self.observation is not None:
            self.observation.update(output=output)

    @property
    def trace_id(self) -> str | None:
        """The Langfuse trace id of this run, or None when untraced."""
        return getattr(self.observation, "trace_id", None) if self.observation else None

    def set_provenance(self, record: dict[str, Any]) -> None:
        """Mark the answer as AI-generated and link its provenance record (ids only)."""
        if self.observation is not None:
            self.observation.update(
                metadata={
                    "ai_generated": True,
                    "provenance_id": record.get("id"),
                    "provenance_signed": record.get("signature") is not None,
                    "provenance_kid": record.get("kid"),
                }
            )

    def set_error(self, message: str) -> None:
        if self.observation is not None:
            self.observation.update(level="ERROR", status_message=message)

    def set_blocked(self, reason: str) -> None:
        """A gateway guardrail blocked the run: a warning, not an error."""
        if self.observation is not None:
            self.observation.update(level="WARNING", status_message=f"guardrail_blocked: {reason}")


@contextmanager
def trace_run(
    question: str,
    *,
    session_id: str,
    user_id: str | None = None,
    tags: Sequence[str] = (),
    langfuse: Any = None,
    make_handler=_make_handler,
) -> Iterator[RunTrace]:
    """Trace one agent run. ``langfuse`` / ``make_handler`` are injectable for tests."""
    all_tags = ["agent-service", *tags]
    meta: dict[str, Any] = {
        "session_id": session_id,
        "trace_name": GATEWAY_TRACE_NAME,
        "tags": ["gateway", *all_tags],
    }
    if user_id:
        meta["trace_user_id"] = user_id
    token = _gateway_metadata.set(meta)
    try:
        langfuse = langfuse if langfuse is not None else get_langfuse()
        with ExitStack() as stack:
            run = RunTrace()
            if langfuse is not None:
                try:
                    from langfuse import propagate_attributes

                    stack.enter_context(
                        propagate_attributes(
                            session_id=session_id,
                            user_id=user_id,
                            tags=all_tags,
                            trace_name=TRACE_NAME,
                        )
                    )
                    run.observation = stack.enter_context(
                        langfuse.start_as_current_observation(
                            name=TRACE_NAME, as_type="agent", input=question
                        )
                    )
                    run.callbacks = [make_handler(langfuse)]
                except Exception:
                    logger.warning("Langfuse tracing setup failed; running untraced", exc_info=True)
                    run = RunTrace()
            yield run
    finally:
        _gateway_metadata.reset(token)


def flush() -> None:
    """Send buffered traces now (call before a short-lived process exits)."""
    langfuse = get_langfuse()
    if langfuse is not None:
        langfuse.flush()
