"""Who a run is for: the tenant and user, passed to the agent as LangGraph runtime context.

The ids come from trusted infrastructure (the backend reads them from headers set by an auth
proxy and sends them as A2A message metadata). The LLM never sees or chooses them: tools read
them from ``ToolRuntime.context``, so a prompt cannot reach another user's memory.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agent_service.config import ANONYMOUS_USER_ID, DEFAULT_TENANT_ID

IDENTITY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class InvalidIdentityError(ValueError):
    """A tenant or user id is not of the form ``[A-Za-z0-9_.-]{1,64}``."""


@dataclass(frozen=True)
class AgentContext:
    tenant_id: str = DEFAULT_TENANT_ID
    user_id: str = ANONYMOUS_USER_ID

    def __post_init__(self) -> None:
        for name in ("tenant_id", "user_id"):
            if not IDENTITY_PATTERN.fullmatch(getattr(self, name)):
                raise InvalidIdentityError(f"invalid {name}")

    @property
    def has_long_term_memory(self) -> bool:
        return self.user_id != ANONYMOUS_USER_ID

    def thread_id(self, conversation_id: str) -> str:
        """Checkpointer key: scoped by tenant and user, so a guessed conversation id from
        another user starts an empty thread instead of resuming theirs."""
        return f"{self.tenant_id}:{self.user_id}:{conversation_id}"

    @classmethod
    def from_metadata(
        cls, metadata: Mapping[str, Any] | None, default_tenant: str, default_user: str
    ) -> AgentContext:
        metadata = metadata or {}
        tenant = str(metadata.get("tenant_id") or "").strip() or default_tenant
        user = str(metadata.get("user_id") or "").strip() or default_user
        return cls(tenant_id=tenant, user_id=user)


def context_of(runtime: Any) -> AgentContext:
    """The run's context, or the anonymous default when the caller passed none."""
    ctx = getattr(runtime, "context", None)
    return ctx if isinstance(ctx, AgentContext) else AgentContext()
