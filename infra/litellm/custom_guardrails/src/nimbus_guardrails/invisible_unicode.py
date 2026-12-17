"""Strip invisible Unicode that can hide instructions from a human reviewer.

Zero-width characters, Unicode tag characters (U+E0000-E007F, "ASCII smuggling"), bidi
controls ("Trojan Source") and variation selectors (one byte per selector, "emoji smuggling")
can carry text the model reads but a person never sees. This guardrail removes them from
every text and tool-call argument it is given. It only masks, it never blocks: a stripped
message still makes sense, and legitimate text rarely contains these characters.

Emoji are kept readable:
- U+FE0F (emoji presentation) is kept when it is alone and follows a symbol or a keycap base
  (``#``, ``*``, ``0``-``9``), e.g. the heart in "I ❤️ it" or "1️⃣". Every other variation
  selector goes: U+FE00-FE0E, the supplement U+E0100-E01EF, and any run of two or more
  selectors (a run carries hidden bytes; a real emoji never needs more than one).
- U+200D (zero-width joiner) is kept between two emoji (family / profession sequences). Anywhere
  else it is stripped like the other zero-width characters.
- U+200C (zero-width non-joiner), which Persian and some Indic scripts use, is stripped as well:
  the knowledge base is English and the text stays readable without it.

LiteLLM loads this file by path (``guardrail: nimbus_guardrails.invisible_unicode.
InvisibleUnicodeGuardrail`` resolves to ``<config dir>/nimbus_guardrails/invisible_unicode.py``)
without importing the package, so the module imports nothing from ``nimbus_guardrails``.
"""

import unicodedata
from typing import Any, Literal

from litellm._logging import verbose_proxy_logger
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.types.utils import GenericGuardrailAPIInputs

ZWJ = "‍"
VS16 = "️"  # emoji presentation selector
KEYCAP_BASES = frozenset("#*0123456789")
# Unicode categories of the characters an emoji presentation selector may follow.
EMOJI_BASE_CATEGORIES = frozenset({"So", "Sk", "Sm", "Po", "Pd"})

_ALWAYS_STRIPPED: tuple[tuple[int, int], ...] = (
    (0x200B, 0x200F),  # zero-width space / non-joiner / joiner, LRM, RLM
    (0x202A, 0x202E),  # bidi embeddings and overrides
    (0x2060, 0x2064),  # word joiner, invisible function application / times / separator / plus
    (0x2066, 0x2069),  # bidi isolates
    (0xFEFF, 0xFEFF),  # zero-width no-break space (BOM)
    (0xE0000, 0xE007F),  # tag characters
)
_VARIATION_SELECTORS: tuple[tuple[int, int], ...] = (
    (0xFE00, 0xFE0F),
    (0xE0100, 0xE01EF),  # variation selectors supplement
)


def _in(ch: str, ranges: tuple[tuple[int, int], ...]) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ranges)


def is_variation_selector(ch: str) -> bool:
    return _in(ch, _VARIATION_SELECTORS)


def is_invisible(ch: str) -> bool:
    """True for every character this guardrail may remove."""
    return _in(ch, _ALWAYS_STRIPPED) or is_variation_selector(ch)


def _is_emoji_base(ch: str) -> bool:
    if ch in KEYCAP_BASES:
        return True
    return ord(ch) > 0x7F and unicodedata.category(ch) in EMOJI_BASE_CATEGORIES


def _is_emoji(ch: str) -> bool:
    return ord(ch) > 0x7F and unicodedata.category(ch) == "So"


def strip_invisible(text: str) -> str:
    """``text`` without hidden characters; emoji sequences survive (see the module docstring)."""
    if not any(is_invisible(ch) for ch in text):
        return text
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if is_variation_selector(ch):
            j = i
            while j < n and is_variation_selector(text[j]):
                j += 1
            # Keep a lone U+FE0F after an emoji base; drop every other selector and every run.
            if j - i == 1 and ch == VS16 and out and _is_emoji_base(out[-1]):
                out.append(ch)
            i = j
            continue
        if ch == ZWJ:
            prev = out[-2] if out and out[-1] == VS16 and len(out) > 1 else (out[-1] if out else "")
            nxt = text[i + 1] if i + 1 < n else ""
            if prev and nxt and _is_emoji(prev) and _is_emoji(nxt):
                out.append(ch)
            i += 1
            continue
        if not _in(ch, _ALWAYS_STRIPPED):
            out.append(ch)
        i += 1
    return "".join(out)


def _clean_tool_call(tool_call: Any) -> int:
    """Strip the arguments of one tool call in place; return how many characters went."""
    if isinstance(tool_call, dict):
        function = tool_call.get("function")
        if isinstance(function, dict) and isinstance(function.get("arguments"), str):
            before = function["arguments"]
            function["arguments"] = strip_invisible(before)
            return len(before) - len(function["arguments"])
        return 0
    function = getattr(tool_call, "function", None)
    arguments = getattr(function, "arguments", None)
    if isinstance(arguments, str):
        cleaned = strip_invisible(arguments)
        if cleaned != arguments:
            function.arguments = cleaned
        return len(arguments) - len(cleaned)
    return 0


class InvisibleUnicodeGuardrail(CustomGuardrail):
    """Mask-only guardrail: removes hidden Unicode from texts and tool-call arguments."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    async def apply_guardrail(
        self,
        inputs: GenericGuardrailAPIInputs,
        request_data: dict,
        input_type: Literal["request", "response"],
        logging_obj: Any = None,
    ) -> GenericGuardrailAPIInputs:
        removed = 0
        texts = inputs.get("texts")
        if texts:
            cleaned = [strip_invisible(t) if isinstance(t, str) else t for t in texts]
            removed += sum(
                len(a) - len(b) for a, b in zip(texts, cleaned, strict=True) if isinstance(a, str)
            )
            inputs["texts"] = cleaned
        for tool_call in inputs.get("tool_calls") or []:
            removed += _clean_tool_call(tool_call)
        if removed:
            # Count only: the hidden text itself may be the attack payload.
            verbose_proxy_logger.warning(
                "%s: removed %d invisible character(s) from the %s",
                self.guardrail_name,
                removed,
                input_type,
            )
        return inputs
