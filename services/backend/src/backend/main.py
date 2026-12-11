"""FastAPI app. Run with ``uv run backend`` (port 8000).

- POST /chat         -> {answer, conversation_id}
- POST /chat/stream  -> Server-Sent Events: status*, answer, done (or error)

A request a gateway guardrail blocked is answered with 422 and ``code: policy_blocked`` (the SSE
``error`` event carries the same), with the agent's generic refusal as ``detail``.
- GET  /health

Both chat endpoints read the caller identity from the X-Tenant-Id / X-User-Id headers (set by an
upstream auth proxy; defaults from DEFAULT_TENANT_ID / DEFAULT_USER_ID) and pass it to the agent.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from backend.agent_client import (
    AgentClient,
    AgentRejectedError,
    AgentTimeoutError,
    AgentUnavailableError,
)
from backend.config import get_settings
from backend.identity import Identity, make_identity_dependency
from backend.schemas import ChatRequest, ChatResponse

POLICY_BLOCKED = "policy_blocked"


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def create_app(agent: AgentClient | None = None) -> FastAPI:
    """Build the app. ``agent`` is injectable (tests pass a fake)."""
    settings = get_settings()
    agent = agent or AgentClient(
        settings.agent_service_url,
        settings.request_timeout,
        api_key=settings.agent_service_api_key,
    )
    app = FastAPI(title="Chat backend")
    get_identity = make_identity_dependency(settings)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/chat",
        response_model=ChatResponse,
        responses={422: {"description": "Declined by a guardrail (code: policy_blocked)"}},
    )
    async def chat(
        req: ChatRequest,
        identity: Identity = Depends(get_identity),  # noqa: B008
    ) -> ChatResponse | JSONResponse:
        conversation_id = req.conversation_id or str(uuid.uuid4())
        try:
            answer = await agent.ask(req.message, conversation_id, identity)
        except AgentRejectedError as e:
            return JSONResponse(status_code=422, content={"detail": str(e), "code": POLICY_BLOCKED})
        except AgentTimeoutError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except AgentUnavailableError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return ChatResponse(answer=answer, conversation_id=conversation_id)

    @app.post("/chat/stream")
    async def chat_stream(
        req: ChatRequest,
        identity: Identity = Depends(get_identity),  # noqa: B008
    ) -> StreamingResponse:
        conversation_id = req.conversation_id or str(uuid.uuid4())

        async def events() -> AsyncIterator[str]:
            try:
                async for event in agent.stream(req.message, conversation_id, identity):
                    yield _sse(event.kind, {"text": event.text})
                yield _sse("done", {"conversation_id": conversation_id})
            except AgentRejectedError as e:
                yield _sse("error", {"status": 422, "detail": str(e), "code": POLICY_BLOCKED})
            except AgentTimeoutError as e:
                yield _sse("error", {"status": 504, "detail": str(e)})
            except AgentUnavailableError as e:
                yield _sse("error", {"status": 502, "detail": str(e)})

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


def main() -> None:
    import uvicorn

    uvicorn.run(
        create_app(),
        host=os.environ.get("BACKEND_HOST", "0.0.0.0"),
        port=int(os.environ.get("BACKEND_PORT", "8000")),
    )


if __name__ == "__main__":
    main()
