"""Gateway, tracing and prompt-management tests: fakes only, no network, no .env needed."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from a2a.helpers import new_text_message
from a2a.types import Role
from fastmcp import FastMCP
from langchain_core.messages import AIMessage, HumanMessage

from agent_service.a2a.executor import OrchestratorExecutor
from agent_service.llm import GatewayChatModel
from agent_service.mcp_tools import McpRetriever, match_tool_name
from agent_service.prompts import (
    DEFAULT_PROMPTS,
    RAG_ANSWER,
    LangfusePromptProvider,
    StaticPromptProvider,
    with_prompt,
)
from agent_service.seed_prompts import seed
from agent_service.tracing import RunTrace, gateway_metadata, trace_run

# --- MCP through the gateway: prefixed tool names -------------------------------------------


def test_match_tool_name_exact_and_prefixed():
    assert match_tool_name(["search_knowledge_base"], "search_knowledge_base") == (
        "search_knowledge_base"
    )
    assert match_tool_name(["knowledge_mcp-web_search", "x"], "web_search") == (
        "knowledge_mcp-web_search"
    )
    with pytest.raises(LookupError):
        match_tool_name(["my_web_search_v2"], "web_search")


def test_retriever_resolves_gateway_prefixed_tool():
    server = FastMCP("gateway")

    @server.tool(name="knowledge_mcp-search_knowledge_base")
    def search(query: str, k: int = 4) -> list[dict[str, str]]:
        return [{"content": query, "source": "faq.md"}]

    docs = asyncio.run(McpRetriever(server, k=1).ainvoke("pto"))
    assert [d.page_content for d in docs] == ["pto"]


# --- Tracing -------------------------------------------------------------------------------


class FakeObservation:
    def __init__(self):
        self.updates: list[dict] = []

    def update(self, **kwargs):
        self.updates.append(kwargs)


class FakeLangfuse:
    def __init__(self):
        self.observations: list[tuple[dict, FakeObservation]] = []

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        obs = FakeObservation()
        self.observations.append((kwargs, obs))
        yield obs


def test_trace_run_records_input_output_and_gateway_metadata():
    lf = FakeLangfuse()
    assert gateway_metadata() is None
    with trace_run(
        "Who is the CEO?", session_id="ctx-9", langfuse=lf, make_handler=lambda _: "handler"
    ) as run:
        assert run.callbacks == ["handler"]
        meta = gateway_metadata()
        assert meta["session_id"] == "ctx-9" and "gateway" in meta["tags"]
        run.set_output("Asha Verma")
    assert gateway_metadata() is None  # reset after the run

    kwargs, obs = lf.observations[0]
    assert kwargs["name"] == "nimbus-assistant" and kwargs["input"] == "Who is the CEO?"
    assert obs.updates == [{"output": "Asha Verma"}]


def test_trace_run_without_langfuse_is_a_noop():
    with trace_run("hi", session_id="s") as run:
        assert run.callbacks == [] and run.observation is None
        run.set_output("ignored")  # must not raise


def test_gateway_model_sends_langfuse_metadata():
    model = GatewayChatModel(model="worker-llm", api_key="sk-test", base_url="http://gw/v1")
    assert "extra_body" not in model._get_request_payload([HumanMessage("x")])
    with trace_run("x", session_id="conv-1", langfuse=None):
        payload = model._get_request_payload([HumanMessage("x")])
    assert payload["extra_body"]["metadata"]["session_id"] == "conv-1"
    assert payload["extra_body"]["metadata"]["trace_name"] == "litellm-gateway"


def test_executor_traces_with_context_id_as_session():
    seen = {}

    @contextmanager
    def fake_trace(question, *, session_id, user_id=None, tags=()):
        run = RunTrace()
        run.set_output = lambda text: seen.update(output=text)
        seen.update(question=question, session_id=session_id, user_id=user_id, tags=list(tags))
        yield run

    class Agent:
        async def astream(self, *args, **kwargs):
            seen["callbacks"] = kwargs["config"]["callbacks"]
            yield {"model": {"messages": [AIMessage("42")]}}

    class Queue:
        async def enqueue_event(self, event):
            pass

    message = new_text_message("meaning?", role=Role.ROLE_USER, context_id="ctx-7")
    message.metadata.update({"tenant_id": "acme", "user_id": "alice"})
    context = SimpleNamespace(message=message, current_task=None)
    asyncio.run(OrchestratorExecutor(Agent(), trace=fake_trace).execute(context, Queue()))
    assert seen == {
        "question": "meaning?",
        "session_id": "ctx-7",
        "user_id": "alice",
        "tags": ["a2a", "tenant:acme"],
        "callbacks": [],
        "output": "42",
    }


# --- Prompt management ---------------------------------------------------------------------


class FakePromptClient:
    def __init__(self, prompts: dict[str, str] | None = None, fail: bool = False):
        self.prompts = dict(prompts or {})
        self.fail = fail
        self.created: list[str] = []

    def get_prompt(self, name, **kwargs):
        if self.fail or name not in self.prompts:
            raise RuntimeError("not found")
        return SimpleNamespace(prompt=self.prompts[name], version=3, is_fallback=False)

    def create_prompt(self, *, name, prompt, **kwargs):
        assert kwargs["labels"] == ["production"]
        self.created.append(name)


def test_langfuse_prompt_provider_and_fallback():
    p = LangfusePromptProvider(FakePromptClient({RAG_ANSWER: "Ctx: {{context}}"})).get(RAG_ANSWER)
    assert p.format(context="abc") == "Ctx: abc" and p.version == 3 and p.source is not None

    fallback = LangfusePromptProvider(FakePromptClient(fail=True)).get(RAG_ANSWER)
    assert fallback.text == DEFAULT_PROMPTS[RAG_ANSWER] and fallback.source is None


def test_with_prompt_only_wraps_langfuse_prompts():
    model = object()
    assert with_prompt(model, StaticPromptProvider().get(RAG_ANSWER)) is model


def test_seed_creates_only_missing_prompts():
    client = FakePromptClient({RAG_ANSWER: "custom"})
    created = seed(client)
    assert RAG_ANSWER not in created
    assert set(created) == set(DEFAULT_PROMPTS) - {RAG_ANSWER}
