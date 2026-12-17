"""Gateway guardrail blocks: detection, polite refusal, turn rollback, withheld tool results."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import openai
from a2a.helpers import new_text_message
from a2a.types import Role, TaskState
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from agent_service.a2a.executor import OrchestratorExecutor
from agent_service.agents.orchestrator import build_orchestrator
from agent_service.guardrails import REFUSAL, ToolResultBlocked, guardrail_block_reason
from agent_service.mcp_tools import WITHHELD, McpRetriever, build_web_search_tool
from agent_service.tracing import RunTrace

BLOCK_TEXT = "Content blocked: credit_card pattern detected"


def _bad_request(message: str) -> openai.BadRequestError:
    """What the OpenAI SDK raises for the gateway's HTTP 400 guardrail response."""
    body = {"error": {"message": str({"error": message, "pattern": "credit_card"}), "code": "400"}}
    response = httpx.Response(400, request=httpx.Request("POST", "http://litellm/v1/chat"))
    return openai.BadRequestError(f"Error code: 400 - {body}", response=response, body=body)


# --- Detection -----------------------------------------------------------------------------


def test_detects_gateway_400_and_extracts_reason():
    assert guardrail_block_reason(_bad_request(BLOCK_TEXT)) == "credit_card pattern detected"


def test_detects_wrapped_and_grouped_blocks():
    try:
        try:
            raise ToolError(BLOCK_TEXT)
        except ToolError as inner:
            raise RuntimeError("tool failed") from inner
    except RuntimeError as outer:
        assert guardrail_block_reason(outer) == "credit_card pattern detected"
    group = ExceptionGroup("tasks", [ValueError("x"), ToolError(BLOCK_TEXT)])
    assert guardrail_block_reason(group) == "credit_card pattern detected"
    assert guardrail_block_reason(ToolResultBlocked("why")) == "why"


def _wrapped_400(message: str) -> openai.BadRequestError:
    """A gateway 400 whose body only carries ``message`` (Presidio / OpenAI moderation style)."""
    body = {"error": {"message": message, "type": "None", "param": "None", "code": "400"}}
    response = httpx.Response(400, request=httpx.Request("POST", "http://litellm/v1/chat"))
    return openai.BadRequestError(f"Error code: 400 - {body}", response=response, body=body)


def test_detects_presidio_block():
    text = (
        "Blocked entity detected: US_SSN by Guardrail: input-pii-highrisk. "
        "This entity is not allowed to be used in this request."
    )
    assert guardrail_block_reason(_wrapped_400(text)) == "presidio: US_SSN"
    assert guardrail_block_reason(RuntimeError(text)) == "presidio: US_SSN"
    assert (
        guardrail_block_reason(
            ToolError("Error: Blocked PII entity detected - Blocked entity detected")
        )
        == "presidio"
    )
    try:
        try:
            raise _wrapped_400(text)
        except openai.BadRequestError as inner:
            raise RuntimeError("model call failed") from inner
    except RuntimeError as outer:
        assert guardrail_block_reason(outer) == "presidio: US_SSN"


def test_detects_openai_moderation_block():
    text = "Violated OpenAI moderation policy"
    assert guardrail_block_reason(_wrapped_400(text)) == "openai_moderation"
    group = ExceptionGroup("tasks", [ValueError("x"), ToolError(f"{text}: violence")])
    assert guardrail_block_reason(group) == "openai_moderation"


def test_ignores_other_errors():
    assert guardrail_block_reason(_bad_request("context length exceeded")) is None
    assert guardrail_block_reason(RuntimeError("boom")) is None


# --- Tracing -------------------------------------------------------------------------------


def test_set_blocked_is_a_warning():
    updates = []
    run = RunTrace(observation=SimpleNamespace(update=lambda **kw: updates.append(kw)))
    run.set_blocked("credit_card pattern detected")
    assert updates == [
        {"level": "WARNING", "status_message": "guardrail_blocked: credit_card pattern detected"}
    ]
    RunTrace().set_blocked("x")  # no Langfuse: no-op


# --- Executor ------------------------------------------------------------------------------


class FakeQueue:
    def __init__(self):
        self.events = []

    async def enqueue_event(self, event):
        self.events.append(event)


class BlockingModel(FakeMessagesListChatModel):
    """Answers normally until ``block`` is set, then fails like a guardrail-blocked call."""

    block: bool = False

    def bind_tools(self, tools, **kwargs):
        return self

    async def _agenerate(self, *args, **kwargs):
        if self.block:
            raise _bad_request(BLOCK_TEXT)
        return await super()._agenerate(*args, **kwargs)


def _context(text: str):
    message = new_text_message(text, role=Role.ROLE_USER, context_id="ctx-g")
    return SimpleNamespace(message=message, current_task=None)


def _texts(events) -> list[str]:
    return [
        e.status.message.parts[0].text
        for e in events
        if e.DESCRIPTOR.name == "TaskStatusUpdateEvent"
    ]


def test_blocked_run_is_rejected_politely_and_rolled_back():
    model = BlockingModel(responses=[AIMessage("Hello!"), AIMessage("Still here.")])
    agent = build_orchestrator(
        model=model, rag_graph=object(), web_agent=object(), memory_client=False
    )
    executor = OrchestratorExecutor(agent, defaults=("default", "alice"))
    thread = {"configurable": {"thread_id": "default:alice:ctx-g"}}

    asyncio.run(executor.execute(_context("hi"), FakeQueue()))
    kept = asyncio.run(agent.aget_state(thread)).values["messages"]

    model.block = True
    queue = FakeQueue()
    asyncio.run(executor.execute(_context("my card is 4111 1111 1111 1111"), queue))

    assert queue.events[-1].status.state == TaskState.TASK_STATE_REJECTED
    assert _texts(queue.events)[-1] == REFUSAL
    assert not any(e.DESCRIPTOR.name == "TaskArtifactUpdateEvent" for e in queue.events)
    assert not any("credit_card" in t for t in _texts(queue.events))  # reason stays internal
    after = asyncio.run(agent.aget_state(thread)).values["messages"]
    assert [m.id for m in after] == [m.id for m in kept]  # the blocked turn was dropped

    model.block = False  # the conversation is still usable
    queue = FakeQueue()
    asyncio.run(executor.execute(_context("hi again"), queue))
    assert queue.events[-1].status.state == TaskState.TASK_STATE_COMPLETED


def test_blocked_run_without_state_still_rejected():
    class Blocked:
        def astream(self, *a, **k):
            raise _bad_request(BLOCK_TEXT)

    queue = FakeQueue()
    asyncio.run(OrchestratorExecutor(Blocked(), defaults=("t", "u")).execute(_context("x"), queue))
    assert queue.events[-1].status.state == TaskState.TASK_STATE_REJECTED


# --- MCP tool results ----------------------------------------------------------------------


def _blocking_server() -> FastMCP:
    mcp = FastMCP("blocked")

    @mcp.tool
    def search_knowledge_base(query: str, k: int = 4) -> list[dict[str, str]]:
        raise ToolError("Content blocked: prompt_injection_jailbreak category keyword detected")

    @mcp.tool
    def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
        raise ToolError("Content blocked: prompt_injection_jailbreak category keyword detected")

    return mcp


def test_blocked_web_results_are_withheld():
    text = asyncio.run(build_web_search_tool(_blocking_server()).ainvoke({"query": "q"}))
    assert text == WITHHELD


def test_blocked_kb_results_are_empty():
    assert asyncio.run(McpRetriever(_blocking_server()).ainvoke("q")) == []


def test_reason_keeps_quoted_rule_text():
    live = (
        "Error code: 400 - Content blocked: prompt_injection_jailbreak conditional match "
        "'pretend + no restrictions' detected (severity: high)"
    )
    assert guardrail_block_reason(RuntimeError(live)) == (
        "prompt_injection_jailbreak conditional match 'pretend + no restrictions' detected "
        "(severity: high)"
    )
