"""Interactive chat with the orchestrator.

Run with ``uv run chat`` (REPL) or ``uv run chat "your question"`` (one-shot).
"""

from __future__ import annotations

import sys
import uuid

from langchain_core.messages import AIMessage, ToolMessage

from e2e_agent.agents.orchestrator import build_orchestrator
from e2e_agent.llm import message_text


def _ask(agent, question: str, thread_id: str) -> None:
    config = {"configurable": {"thread_id": thread_id}}
    final = ""
    for update in agent.stream(
        {"messages": [{"role": "user", "content": question}]},
        config=config,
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
    print(f"\nAssistant: {final}\n")


def main() -> None:
    agent = build_orchestrator()
    thread_id = str(uuid.uuid4())

    if len(sys.argv) > 1:
        _ask(agent, " ".join(sys.argv[1:]), thread_id)
        return

    print("Orchestrator chat (RAG over pgvector + web search). Type 'exit' to quit.\n")
    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if question.lower() in {"exit", "quit", ":q"}:
            break
        if question:
            _ask(agent, question, thread_id)


if __name__ == "__main__":
    main()
