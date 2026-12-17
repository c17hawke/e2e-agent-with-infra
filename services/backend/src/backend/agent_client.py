"""Client for the agent service (A2A). Also usable as a CLI: ``uv run backend-client "question"``.

The backend talks to the agent only through this module and never imports LangGraph.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from a2a.client import (
    A2AClientError,
    A2AClientTimeoutError,
    AgentCardResolutionError,
    ClientCallContext,
    ClientConfig,
    create_client,
)
from a2a.helpers import (
    get_artifact_text,
    get_message_text,
    get_stream_response_text,
    new_text_message,
)
from a2a.types import Artifact, Message, Role, SendMessageRequest, TaskState
from google.protobuf.json_format import MessageToDict
from google.protobuf.message import Message as ProtoMessage

from backend.identity import Identity
from backend.provenance import Provenance, parse_provenance


class AgentUnavailableError(RuntimeError):
    """The agent service could not be reached or returned an error."""


class AgentTimeoutError(RuntimeError):
    """The agent service did not answer in time."""


class AgentRejectedError(RuntimeError):
    """The agent declined the request (a gateway guardrail blocked it).

    The message is the agent's generic refusal; the reason is never sent to clients.
    """


REFUSAL = "Sorry, I can't help with that request."

logger = logging.getLogger(__name__)

# How LiteLLM's guardrails word a block (keep in step with agent-service guardrails.py). Chat-mode
# guardrails also run on the gateway's A2A route, so a block can hit this hop directly: the
# backend -> agent request (content filter, Presidio, moderation on the user message) or the
# agent's answer on its way back. It must become the same generic refusal, never a 502 that
# carries the reason.
GUARDRAIL_MARKERS = (
    "Content blocked:",  # litellm_content_filter and our custom guardrails
    "Blocked entity detected",  # presidio BLOCK
    "Violated OpenAI moderation policy",  # openai_moderation
)


def guardrail_block_text(exc: BaseException) -> str | None:
    """The gateway's block message if ``exc`` (or its cause/context) is a guardrail block."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        texts = [str(current)]
        response = getattr(current, "response", None)
        if isinstance(response, httpx.Response):
            try:
                texts.append(response.text)
            except httpx.ResponseNotRead:
                pass
        for text in texts:
            if any(marker in text for marker in GUARDRAIL_MARKERS):
                return text
        current = current.__cause__ or current.__context__
    return None


@dataclass(frozen=True)
class AgentEvent:
    kind: Literal["status", "answer"]
    text: str
    # The answer artifact's metadata as a plain dict (``provenance``, ``ai_generated``), or
    # None when the agent sent none (an older agent service).
    metadata: dict[str, Any] | None = None

    @property
    def provenance(self) -> Provenance | None:
        return parse_provenance(self.metadata)


@dataclass(frozen=True)
class AgentAnswer:
    text: str
    provenance: Provenance | None = None


def metadata_dict(metadata: Any) -> dict[str, Any] | None:
    """A2A metadata (a protobuf ``Struct`` in a2a-sdk, or already a dict) as a plain dict."""
    if metadata is None:
        return None
    if isinstance(metadata, ProtoMessage):
        metadata = MessageToDict(metadata)
    return dict(metadata) if isinstance(metadata, dict) and metadata else None


def _artifact_metadata(artifacts: list[Artifact]) -> dict[str, Any] | None:
    """Metadata of the answer artifact: the first one carrying provenance, else the first set."""
    found = [m for m in (metadata_dict(a.metadata) for a in artifacts) if m]
    return next((m for m in found if "provenance" in m), found[0] if found else None)


def _build_message(text: str, context_id: str, identity: Identity | None = None) -> Message:
    """The user's A2A message; the identity (if any) travels in the message metadata."""
    msg = new_text_message(text, role=Role.ROLE_USER, context_id=context_id)
    if identity is not None:
        msg.metadata.update({"tenant_id": identity.tenant_id, "user_id": identity.user_id})
    return msg


class AgentClient:
    """A2A client for the agent, called directly or through the LiteLLM A2A gateway.

    ``api_key`` (a LiteLLM key) is sent as ``Authorization: Bearer`` on the agent-card fetch
    and on every JSON-RPC call; leave it unset when calling agent-service directly.
    """

    def __init__(self, url: str, timeout: float = 120.0, api_key: str | None = None) -> None:
        self._url = url
        self._timeout = timeout
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async def stream(
        self, message: str, context_id: str, identity: Identity | None = None
    ) -> AsyncIterator[AgentEvent]:
        """Send one message; yield progress ("status") events and then the "answer"."""
        try:
            async with httpx.AsyncClient(headers=self._headers, timeout=self._timeout) as http:
                client = await create_client(
                    self._url,
                    client_config=ClientConfig(httpx_client=http),
                    resolver_http_kwargs={"headers": self._headers} if self._headers else None,
                )
                request = SendMessageRequest(message=_build_message(message, context_id, identity))
                call = ClientCallContext(timeout=self._timeout)
                answer = ""
                metadata: dict[str, Any] | None = None
                async for chunk in client.send_message(request, context=call):
                    if chunk.HasField("status_update"):
                        status = chunk.status_update.status
                        text = get_stream_response_text(chunk)
                        if status.state == TaskState.TASK_STATE_FAILED:
                            raise AgentUnavailableError(text or "The agent failed to answer.")
                        if status.state == TaskState.TASK_STATE_REJECTED:
                            raise AgentRejectedError(text or REFUSAL)
                        if text:
                            yield AgentEvent("status", text)
                    elif chunk.HasField("artifact_update"):
                        answer = get_stream_response_text(chunk)
                        metadata = _artifact_metadata([chunk.artifact_update.artifact]) or metadata
                    elif chunk.HasField("task"):
                        # Non-streaming peers (or a gateway card without capabilities.streaming)
                        # answer with one final Task instead of incremental events.
                        task = chunk.task
                        text = get_message_text(task.status.message)
                        if task.status.state == TaskState.TASK_STATE_FAILED:
                            raise AgentUnavailableError(text or "The agent failed to answer.")
                        if task.status.state == TaskState.TASK_STATE_REJECTED:
                            raise AgentRejectedError(text or REFUSAL)
                        texts = [get_artifact_text(a) for a in task.artifacts]
                        answer = "\n".join(t for t in texts if t) or answer
                        metadata = _artifact_metadata(list(task.artifacts)) or metadata
                yield AgentEvent("answer", answer, metadata)
        except A2AClientTimeoutError as e:
            raise AgentTimeoutError("The agent service timed out.") from e
        except (A2AClientError, AgentCardResolutionError, httpx.HTTPError, OSError) as e:
            blocked = guardrail_block_text(e)
            if blocked is not None:
                # The reason goes to the log only (CLAUDE.md: never show users why).
                logger.warning("Gateway guardrail blocked the A2A call: %s", blocked[:500])
                raise AgentRejectedError(REFUSAL) from e
            raise AgentUnavailableError(f"Agent service unavailable: {e}") from e

    async def ask(
        self, message: str, context_id: str, identity: Identity | None = None
    ) -> AgentAnswer:
        """The final answer and its provenance record (None from an agent that sends none)."""
        answer = AgentAnswer("")
        async for event in self.stream(message, context_id, identity):
            if event.kind == "answer":
                answer = AgentAnswer(event.text, event.provenance)
        return answer


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # answers may hold characters cp1252 can't print
    parser = argparse.ArgumentParser(description="Ask the agent service a question over A2A.")
    parser.add_argument("question")
    parser.add_argument(
        "--url", default=os.environ.get("AGENT_SERVICE_URL", "http://localhost:9999")
    )
    parser.add_argument("--context", default=str(uuid.uuid4()), help="conversation id")
    parser.add_argument(
        "--api-key",
        default=os.environ.get("AGENT_SERVICE_API_KEY") or None,
        help="LiteLLM key, when --url is the LiteLLM A2A gateway",
    )
    parser.add_argument("--tenant", default=None, help="tenant id (metadata tenant_id)")
    parser.add_argument("--user", default=None, help="user id (metadata user_id)")
    args = parser.parse_args()
    identity = (
        Identity(args.tenant or "dev", args.user or "anonymous")
        if args.tenant or args.user
        else None
    )

    async def run() -> None:
        client = AgentClient(args.url, api_key=args.api_key)
        async for event in client.stream(args.question, args.context, identity):
            print(
                f"  [{event.kind}] {event.text}" if event.kind == "status" else f"\n{event.text}\n"
            )

    asyncio.run(run())


if __name__ == "__main__":
    main()
