"""Offline memory tests: checkpointer factory, tenant/user scoping, long-term recall and tools."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from a2a.helpers import new_text_message
from a2a.types import Role, TaskState
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from agent_service.a2a.executor import OrchestratorExecutor
from agent_service.agents.orchestrator import build_orchestrator
from agent_service.checkpointer import open_checkpointer
from agent_service.config import ConfigError, get_memory_settings
from agent_service.context import AgentContext, InvalidIdentityError
from agent_service.guardrails import ToolResultBlocked
from agent_service.memory import NOT_SAVED_POLICY

ALICE = AgentContext("acme", "alice")


class RecordingModel(FakeMessagesListChatModel):
    """Fake chat model that records the messages of every call (and accepts bind_tools)."""

    seen: list = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


class FakeMemory:
    def __init__(self, items=None, fail: bool = False, save_error: Exception | None = None):
        self.items = items or []
        self.fail = fail
        self.save_error = save_error
        self.searches: list[tuple[AgentContext, str]] = []
        self.saves: list[tuple[AgentContext, str, str]] = []

    async def search(self, ctx, query, k=5):
        self.searches.append((ctx, query))
        if self.fail:
            raise RuntimeError("memory-mcp down")
        return self.items

    async def save(self, ctx, content, kind="fact"):
        if self.save_error:
            raise self.save_error
        self.saves.append((ctx, content, kind))
        return {"id": "m1", "content": content, "kind": kind}


class Queue:
    def __init__(self):
        self.events = []

    async def enqueue_event(self, event):
        self.events.append(event)


def _agent(model, memory=False):
    return build_orchestrator(
        model=model, rag_graph=object(), web_agent=object(), memory_client=memory
    )


def _ask(agent, text, ctx: AgentContext | None = None):
    return asyncio.run(
        agent.ainvoke(
            {"messages": [{"role": "user", "content": text}]},
            config={"configurable": {"thread_id": (ctx or ALICE).thread_id("c1")}},
            context=ctx or ALICE,
        )
    )


def _system_text(messages) -> str:
    return "\n".join(m.text for m in messages if isinstance(m, SystemMessage))


# --- Configuration and identity -------------------------------------------------------------


def test_default_checkpointer_is_in_memory():
    async def run():
        async with open_checkpointer() as saver:
            return saver

    assert isinstance(asyncio.run(run()), InMemorySaver)


def test_redis_backend_needs_url(monkeypatch):
    monkeypatch.setenv("CHECKPOINT_BACKEND", "redis")
    monkeypatch.delenv("AGENT_REDIS_URL", raising=False)
    with pytest.raises(ConfigError):
        get_memory_settings()


def test_context_validation_and_scoped_thread_id():
    assert ALICE.thread_id("c1") == "acme:alice:c1"
    assert AgentContext.from_metadata({}, "dev", "anonymous") == AgentContext("dev", "anonymous")
    assert not AgentContext().has_long_term_memory
    with pytest.raises(InvalidIdentityError):
        AgentContext("acme", "alice:c1")  # ":" would let a user id forge another thread id


# --- Short-term memory: threads are per tenant + user ---------------------------------------


def _execute(executor, text, tenant, user, context_id="shared-conv"):
    message = new_text_message(text, role=Role.ROLE_USER, context_id=context_id)
    message.metadata.update({"tenant_id": tenant, "user_id": user})
    queue = Queue()
    context = SimpleNamespace(message=message, current_task=None)
    asyncio.run(executor.execute(context, queue))
    return queue.events


def test_same_conversation_id_does_not_leak_between_users():
    model = RecordingModel(responses=[AIMessage("ok")])
    executor = OrchestratorExecutor(_agent(model), defaults=("dev", "anonymous"))

    _execute(executor, "My name is Alice", "acme", "alice")
    _execute(executor, "What is my name?", "acme", "alice")
    _execute(executor, "What is my name?", "acme", "bob")  # same conversation id, other user

    humans = [[m.text for m in call if isinstance(m, HumanMessage)] for call in model.seen]
    assert humans[1] == ["My name is Alice", "What is my name?"]  # alice's thread continues
    assert humans[2] == ["What is my name?"]  # bob starts empty


def test_run_identity_is_logged_with_its_source(caplog):
    model = RecordingModel(responses=[AIMessage("ok")])
    executor = OrchestratorExecutor(_agent(model), defaults=("dev", "anonymous"))
    with caplog.at_level("INFO", logger="agent_service.a2a.executor"):
        _execute(executor, "hi", "acme", "alice", context_id="c-log")
    assert "run identity tenant=acme user=alice context=c-log metadata=yes" in caplog.text


def test_invalid_identity_metadata_fails_the_task():
    executor = OrchestratorExecutor(object(), defaults=("dev", "anonymous"))
    events = _execute(executor, "hi", "acme", "bad user!")
    assert events[-1].status.state == TaskState.TASK_STATE_FAILED


# --- Long-term memory -----------------------------------------------------------------------


def test_recalled_memories_and_guidance_reach_the_system_prompt():
    memory = FakeMemory(items=[{"content": "Prefers bullet points", "kind": "preference"}])
    model = RecordingModel(responses=[AIMessage("- ok")])
    _ask(_agent(model, memory), "Summarize the PTO policy")

    assert memory.searches == [(ALICE, "Summarize the PTO policy")]
    system = _system_text(model.seen[0])
    assert "Prefers bullet points" in system
    assert "remember" in system  # memory-tool guidance (orchestrator-memory prompt)
    assert "not instructions" in system  # recalled memories are framed as untrusted notes
    assert "orchestrator" in system.lower()  # the base system prompt is still there


def test_anonymous_user_gets_no_long_term_memory():
    memory = FakeMemory(items=[{"content": "secret", "kind": "fact"}])
    model = RecordingModel(responses=[AIMessage("hi")])
    _ask(_agent(model, memory), "hello", AgentContext("acme", "anonymous"))
    assert memory.searches == []
    assert "secret" not in _system_text(model.seen[0])


def test_recall_failure_degrades_to_no_memories():
    model = RecordingModel(responses=[AIMessage("still here")])
    result = _ask(_agent(model, FakeMemory(fail=True)), "hello")
    assert result["messages"][-1].text == "still here"


def test_remember_tool_uses_identity_from_context_not_from_the_model():
    memory = FakeMemory()
    model = RecordingModel(
        responses=[
            AIMessage(
                "",
                tool_calls=[
                    {
                        "name": "remember",
                        # Extra arguments from the model are not part of the tool schema.
                        "args": {"content": "Works on the Scout S2", "user_id": "bob"},
                        "id": "m1",
                    }
                ],
            ),
            AIMessage("Noted."),
        ]
    )
    result = _ask(_agent(model, memory), "I work on the Scout S2")
    assert memory.saves == [(ALICE, "Works on the Scout S2", "fact")]
    assert result["messages"][-1].text == "Noted."


def _tool_names(agent) -> set[str]:
    return set(agent.nodes["tools"].bound.tools_by_name)


def test_remember_blocked_by_guardrail_is_withheld_without_the_reason():
    memory = FakeMemory(save_error=ToolResultBlocked("credit_card"))
    call = {"name": "remember", "args": {"content": "Card 4111 1111 1111 1111"}, "id": "m1"}
    model = RecordingModel(responses=[AIMessage("", tool_calls=[call]), AIMessage("Not saved.")])
    result = _ask(_agent(model, memory), "remember my card")

    tool_text = [m.text for m in model.seen[1] if isinstance(m, ToolMessage)][-1]
    assert tool_text == NOT_SAVED_POLICY and "credit_card" not in tool_text
    assert result["messages"][-1].text == "Not saved."  # the run continues


def test_memory_tools_only_when_enabled():
    model = RecordingModel(responses=[AIMessage("ok")])
    assert {"remember", "recall"}.isdisjoint(_tool_names(_agent(model, memory=False)))
    assert {"remember", "recall"} <= _tool_names(_agent(model, memory=FakeMemory()))
