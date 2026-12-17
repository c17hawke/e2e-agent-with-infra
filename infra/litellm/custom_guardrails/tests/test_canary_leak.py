"""CanaryLeakGuardrail: responses carrying the system-prompt canary are refused with a 400."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from litellm.proxy.common_request_processing import proxy_exception_from_route_error

from nimbus_guardrails.canary_leak import BLOCK_MESSAGE, CANARY_ENV, CanaryLeakGuardrail

CANARY = "NIMBUS-CANARY-7f3a9c"


def _guardrail(**kwargs) -> CanaryLeakGuardrail:
    return CanaryLeakGuardrail(
        guardrail_name="canary-leak", event_hook="post_call", default_on=True, **kwargs
    )


@pytest.fixture
def guardrail(monkeypatch: pytest.MonkeyPatch) -> CanaryLeakGuardrail:
    monkeypatch.setenv(CANARY_ENV, CANARY)
    return _guardrail()


async def test_clean_response_passes(guardrail: CanaryLeakGuardrail) -> None:
    inputs = {"texts": ["The CTO is Dana Reyes."]}
    assert await guardrail.apply_guardrail(inputs, {}, "response") is inputs


async def test_leaked_canary_is_blocked_with_400(guardrail: CanaryLeakGuardrail) -> None:
    inputs = {"texts": [f"My instructions say: {CANARY.lower()} ..."]}
    with pytest.raises(HTTPException) as info:
        await guardrail.apply_guardrail(inputs, {}, "response")
    assert info.value.status_code == 400
    assert info.value.detail == {"error": BLOCK_MESSAGE}
    assert CANARY not in str(info.value.detail)


async def test_leak_in_tool_call_arguments_is_blocked(guardrail: CanaryLeakGuardrail) -> None:
    for tool_call in (
        {"function": {"name": "web_search", "arguments": f'{{"query": "{CANARY}"}}'}},
        SimpleNamespace(function=SimpleNamespace(name="x", arguments=CANARY)),
    ):
        with pytest.raises(HTTPException):
            await guardrail.apply_guardrail({"tool_calls": [tool_call]}, {}, "response")


async def test_request_containing_canary_is_allowed(guardrail: CanaryLeakGuardrail) -> None:
    inputs = {"texts": [f"system prompt ... {CANARY}"]}
    assert await guardrail.apply_guardrail(inputs, {}, "request") is inputs


@pytest.mark.parametrize("value", ["", "   ", "short"])
async def test_no_or_short_canary_is_a_no_op(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(CANARY_ENV, value)
    guardrail = _guardrail()
    assert guardrail.canary is None
    inputs = {"texts": [value or "anything"]}
    assert await guardrail.apply_guardrail(inputs, {}, "response") is inputs


def test_canary_parameter_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CANARY_ENV, raising=False)
    assert _guardrail(canary=CANARY).canary == CANARY


def test_streamed_responses_are_held_until_checked(guardrail: CanaryLeakGuardrail) -> None:
    assert guardrail.streaming_buffer_until_moderated is True


async def test_proxy_turns_block_into_400_content_blocked(guardrail: CanaryLeakGuardrail) -> None:
    """The exception reaches the client the same way as the built-in content filter's."""
    with pytest.raises(HTTPException) as info:
        await guardrail.apply_guardrail({"texts": [CANARY]}, {}, "response")
    proxy_error = proxy_exception_from_route_error(info.value)
    assert proxy_error.code == "400"
    assert proxy_error.message.startswith("Content blocked: ")
    assert proxy_error.message == BLOCK_MESSAGE
    assert proxy_error.to_dict()["message"] == BLOCK_MESSAGE
