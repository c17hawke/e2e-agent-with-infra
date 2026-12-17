"""Block a model response that leaks the system-prompt canary.

The agent's system prompts carry a secret marker (``PROMPT_CANARY``). It has no other use, so
if it ever shows up in what the model returns, the model is reciting its instructions (a
prompt-extraction attack worked) and the response is refused.

The block mirrors LiteLLM's built-in content filter exactly: ``fastapi.HTTPException`` with
status 400 and ``detail={"error": "Content blocked: <reason>"}``. The proxy turns that into an
OpenAI-style 400 whose message is ``Content blocked: system prompt canary leaked``, which
agent-service already recognises as a policy block. A bare exception would become a 500 that
the OpenAI client retries.

With no canary configured the guardrail does nothing. The canary value is never logged or put in
the error. Like ``invisible_unicode``, this file is loaded by path and imports nothing from
``nimbus_guardrails``.
"""

import os
from typing import Any, Literal

from fastapi import HTTPException
from litellm._logging import verbose_proxy_logger
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.types.utils import GenericGuardrailAPIInputs

CANARY_ENV = "PROMPT_CANARY"
BLOCK_MESSAGE = "Content blocked: system prompt canary leaked"
# Shorter canaries would match ordinary words; treat them as unset.
MIN_CANARY_LENGTH = 8


def _tool_call_arguments(tool_call: Any) -> str:
    if isinstance(tool_call, dict):
        function = tool_call.get("function")
        arguments = function.get("arguments") if isinstance(function, dict) else None
    else:
        arguments = getattr(getattr(tool_call, "function", None), "arguments", None)
    return arguments if isinstance(arguments, str) else ""


class CanaryLeakGuardrail(CustomGuardrail):
    """Block-only output guardrail. Set ``mode: post_call``."""

    def __init__(
        self,
        canary: str | None = None,
        streaming_buffer_until_moderated: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        value = (canary if canary is not None else os.environ.get(CANARY_ENV, "")).strip()
        self.canary: str | None = value if len(value) >= MIN_CANARY_LENGTH else None
        if value and self.canary is None:
            verbose_proxy_logger.warning(
                "%s: %s is shorter than %d characters, canary check disabled",
                self.guardrail_name,
                CANARY_ENV,
                MIN_CANARY_LENGTH,
            )
        # Read by LiteLLM's streaming hook: hold a streamed response until the end-of-stream
        # check passes, so no part of a leak reaches the client. Safe because this guardrail
        # never rewrites content, it only blocks.
        self.streaming_buffer_until_moderated = streaming_buffer_until_moderated

    def leaks(self, text: str) -> bool:
        return self.canary is not None and self.canary.casefold() in text.casefold()

    async def apply_guardrail(
        self,
        inputs: GenericGuardrailAPIInputs,
        request_data: dict,
        input_type: Literal["request", "response"],
        logging_obj: Any = None,
    ) -> GenericGuardrailAPIInputs:
        # Requests legitimately contain the canary (it is in the system prompt).
        if self.canary is None or input_type != "response":
            return inputs
        texts = [t for t in inputs.get("texts") or [] if isinstance(t, str)]
        texts += [_tool_call_arguments(tc) for tc in inputs.get("tool_calls") or []]
        if any(self.leaks(t) for t in texts):
            verbose_proxy_logger.warning(BLOCK_MESSAGE)
            raise HTTPException(status_code=400, detail={"error": BLOCK_MESSAGE})
        return inputs
