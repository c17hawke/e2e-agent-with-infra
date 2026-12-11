"""Interactive chat with the orchestrator.

Run with ``uv run chat`` (REPL) or ``uv run chat "your question"`` (one-shot). The tenant and
user are ``DEFAULT_TENANT_ID`` / ``DEFAULT_USER_ID``; conversation memory uses the configured
``CHECKPOINT_BACKEND``.
"""

from __future__ import annotations

import asyncio
import sys
import uuid

from langchain_core.messages import AIMessage, ToolMessage

from agent_service import tracing
from agent_service.agents.orchestrator import build_orchestrator
from agent_service.checkpointer import open_checkpointer
from agent_service.config import get_memory_settings
from agent_service.context import AgentContext
from agent_service.llm import message_text


async def _ask(agent, question: str, conversation_id: str, ctx: AgentContext) -> None:
    final = ""
    with tracing.trace_run(
        question, session_id=conversation_id, user_id=ctx.user_id, tags=["cli"]
    ) as run:
        config = {
            "configurable": {"thread_id": ctx.thread_id(conversation_id)},
            "callbacks": run.callbacks,
            "run_name": "orchestrator",
        }
        async for update in agent.astream(
            {"messages": [{"role": "user", "content": question}]},
            config=config,
            context=ctx,
            stream_mode="updates",
        ):
            for node_output in update.values():
                if not node_output:
                    continue
                for msg in node_output.get("messages", []):
                    if isinstance(msg, AIMessage) and msg.tool_calls:
                        for call in msg.tool_calls:
                            arg = next(iter(call["args"].values()), "")
                            print(f"  -> {call['name']}({arg!r})")
                    elif isinstance(msg, ToolMessage):
                        print(f"  <- {msg.name} returned {len(message_text(msg))} chars")
                    elif isinstance(msg, AIMessage):
                        final = message_text(msg)
        run.set_output(final)
    print(f"\nAssistant: {final}\n")


async def _run(argv: list[str]) -> None:
    settings = get_memory_settings()
    ctx = AgentContext(settings.default_tenant_id, settings.default_user_id)
    conversation_id = str(uuid.uuid4())
    async with open_checkpointer(settings) as checkpointer:
        agent = build_orchestrator(checkpointer=checkpointer)
        if argv:
            await _ask(agent, " ".join(argv), conversation_id, ctx)
            return

        print("Orchestrator chat (RAG over pgvector + web search). Type 'exit' to quit.\n")
        while True:
            try:
                question = (await asyncio.to_thread(input, "You: ")).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if question.lower() in {"exit", "quit", ":q"}:
                break
            if question:
                await _ask(agent, question, conversation_id, ctx)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # answers may hold characters cp1252 can't print
    try:
        asyncio.run(_run(sys.argv[1:]))
    finally:
        tracing.flush()


if __name__ == "__main__":
    main()
