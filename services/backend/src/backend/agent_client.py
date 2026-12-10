"""Client for the agent service (A2A). Also usable as a CLI: ``uv run backend-client "question"``.

The backend talks to the agent only through this module and never imports LangGraph.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

import httpx
from a2a.client import (
    A2AClientError,
    A2AClientTimeoutError,
    AgentCardResolutionError,
    ClientCallContext,
    create_client,
)
from a2a.helpers import get_stream_response_text, new_text_message
from a2a.types import Role, SendMessageRequest, TaskState


class AgentUnavailableError(RuntimeError):
    """The agent service could not be reached or returned an error."""


class AgentTimeoutError(RuntimeError):
    """The agent service did not answer in time."""


@dataclass(frozen=True)
class AgentEvent:
    kind: Literal["status", "answer"]
    text: str


class AgentClient:
    def __init__(self, url: str, timeout: float = 120.0) -> None:
        self._url = url
        self._timeout = timeout

    async def stream(self, message: str, context_id: str) -> AsyncIterator[AgentEvent]:
        """Send one message; yield progress ("status") events and then the "answer"."""
        try:
            client = await create_client(self._url)
            request = SendMessageRequest(
                message=new_text_message(message, role=Role.ROLE_USER, context_id=context_id)
            )
            call = ClientCallContext(timeout=self._timeout)
            answer = ""
            async for chunk in client.send_message(request, context=call):
                if chunk.HasField("status_update"):
                    status = chunk.status_update.status
                    text = get_stream_response_text(chunk)
                    if status.state == TaskState.TASK_STATE_FAILED:
                        raise AgentUnavailableError(text or "The agent failed to answer.")
                    if text:
                        yield AgentEvent("status", text)
                elif chunk.HasField("artifact_update"):
                    answer = get_stream_response_text(chunk)
            yield AgentEvent("answer", answer)
        except A2AClientTimeoutError as e:
            raise AgentTimeoutError("The agent service timed out.") from e
        except (A2AClientError, AgentCardResolutionError, httpx.HTTPError, OSError) as e:
            raise AgentUnavailableError(f"Agent service unavailable: {e}") from e

    async def ask(self, message: str, context_id: str) -> str:
        answer = ""
        async for event in self.stream(message, context_id):
            if event.kind == "answer":
                answer = event.text
        return answer


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # answers may hold characters cp1252 can't print
    parser = argparse.ArgumentParser(description="Ask the agent service a question over A2A.")
    parser.add_argument("question")
    parser.add_argument(
        "--url", default=os.environ.get("AGENT_SERVICE_URL", "http://localhost:9999")
    )
    parser.add_argument("--context", default=str(uuid.uuid4()), help="conversation id")
    args = parser.parse_args()

    async def run() -> None:
        async for event in AgentClient(args.url).stream(args.question, args.context):
            print(
                f"  [{event.kind}] {event.text}" if event.kind == "status" else f"\n{event.text}\n"
            )

    asyncio.run(run())


if __name__ == "__main__":
    main()
