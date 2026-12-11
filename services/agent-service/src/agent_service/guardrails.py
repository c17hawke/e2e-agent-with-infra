"""Recognise calls that a LiteLLM guardrail blocked.

The gateway's guardrails (``guardrails:`` in ``infra/litellm/config.yaml``, built-in
``litellm_content_filter``) reject a chat call with HTTP 400 and an error that starts with
``Content blocked:``, and a blocked MCP tool call comes back as a tool error with the same text.
The SDKs wrap these (``openai.BadRequestError``, fastmcp ``ToolError``, anyio exception
groups), so the check walks the whole exception chain for the marker.

The reason (which rule matched) is for logs and traces only. Users only ever see ``REFUSAL``.
"""

from __future__ import annotations

import re

REFUSAL = "Sorry, I can't help with that request."

# Error text the gateway uses when a guardrail blocks a call. Keep every variant here.
BLOCK_MARKERS: tuple[str, ...] = ("Content blocked:",)

# "Content blocked: <rule> ... detected[ (severity: high)]"; the rule text may hold quotes.
_REASON = re.compile(r"Content blocked:\s*(.*?detected(?:\s*\(severity:\s*\w+\))?)")
_REASON_FALLBACK = re.compile(r"Content blocked:\s*([^'\"}\n]+)")


class ToolResultBlocked(RuntimeError):
    """An MCP tool call or its result was blocked by a gateway guardrail."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Content blocked: {reason}")
        self.reason = reason


def _chain(exc: BaseException):
    """Yield ``exc``, its causes / contexts and the members of exception groups, once each."""
    seen: set[int] = set()
    stack = [exc]
    while stack:
        e = stack.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        stack.extend(getattr(e, "exceptions", ()) or ())
        stack.extend([e.__cause__, e.__context__])


def _texts(exc: BaseException) -> list[str]:
    texts = [str(exc)]
    body = getattr(exc, "body", None)  # openai.APIStatusError keeps the parsed JSON body
    if body is not None:
        texts.append(str(body))
    return texts


def guardrail_block_reason(exc: BaseException) -> str | None:
    """The guardrail's reason if ``exc`` (or anything it wraps) is a guardrail block, else None."""
    for e in _chain(exc):
        if isinstance(e, ToolResultBlocked):
            return e.reason
        for text in _texts(e):
            if any(marker in text for marker in BLOCK_MARKERS):
                match = _REASON.search(text) or _REASON_FALLBACK.search(text)
                return match.group(1).strip() if match else "blocked by guardrail"
    return None
