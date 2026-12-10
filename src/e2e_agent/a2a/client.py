"""Tiny A2A client: ``uv run a2a-client "question" [--url URL] [--context ID]``.

Also the template for the FastAPI backend's calls to the agent service.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid

from a2a.client import ClientCallContext, create_client
from a2a.helpers import get_stream_response_text, new_text_message
from a2a.types import Role, SendMessageRequest, TaskState


async def ask(
    url: str, question: str, context_id: str | None = None, timeout: float = 120.0
) -> str:
    """Send one question and return the agent's answer text (the last artifact)."""
    client = await create_client(url)
    message = new_text_message(question, role=Role.ROLE_USER, context_id=context_id)
    answer = ""
    # The agent can be silent for a while during retrieval/LLM calls, so allow a long read.
    call = ClientCallContext(timeout=timeout)
    async for chunk in client.send_message(SendMessageRequest(message=message), context=call):
        if chunk.HasField("status_update"):
            text = get_stream_response_text(chunk)
            if text:
                print(f"  [{TaskState.Name(chunk.status_update.status.state)}] {text}")
        elif chunk.HasField("artifact_update"):
            answer = get_stream_response_text(chunk)
    return answer


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # answers may hold characters cp1252 can't print
    parser = argparse.ArgumentParser(description="Ask the A2A agent service a question.")
    parser.add_argument("question")
    parser.add_argument("--url", default=os.environ.get("A2A_URL", "http://localhost:9999"))
    parser.add_argument("--context", default=str(uuid.uuid4()), help="conversation id")
    args = parser.parse_args()
    print(f"\nAssistant: {asyncio.run(ask(args.url, args.question, args.context))}\n")


if __name__ == "__main__":
    main()
