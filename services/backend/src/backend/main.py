"""FastAPI app. Run with ``uv run backend`` (port 8000).

- POST /chat         -> {answer, conversation_id, ai_generated, provenance}
- POST /chat/stream  -> Server-Sent Events: status*, answer, done (or error)
- POST /export       -> the answer as a Markdown, PDF or DOCX download, labelled AI-generated

Chat and export responses carry ``X-AI-Generated: true``. ``provenance`` is the agent's signed
record (hash of the answer, Ed25519 signature); ``/export`` checks it against
``PROVENANCE_PUBLIC_KEY`` first and answers 400 ``code: provenance_invalid`` on a mismatch.

A request a gateway guardrail blocked is answered with 422 and ``code: policy_blocked`` (the SSE
``error`` event carries the same), with the agent's generic refusal as ``detail``.
- GET  /health

The chat and export endpoints read the caller identity from the X-Tenant-Id / X-User-Id headers
(set by an upstream auth proxy; defaults from DEFAULT_TENANT_ID / DEFAULT_USER_ID).
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from backend.agent_client import (
    AgentClient,
    AgentRejectedError,
    AgentTimeoutError,
    AgentUnavailableError,
)
from backend.config import get_settings
from backend.exporter import MEDIA_TYPES, export
from backend.identity import Identity, make_identity_dependency
from backend.provenance import verify
from backend.schemas import ChatRequest, ChatResponse, ExportRequest

POLICY_BLOCKED = "policy_blocked"
PROVENANCE_INVALID = "provenance_invalid"
AI_HEADER = {"X-AI-Generated": "true"}

logger = logging.getLogger(__name__)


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
            expose_headers=["Content-Disposition", "X-AI-Generated"],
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
        response: Response,
        identity: Identity = Depends(get_identity),  # noqa: B008
    ) -> ChatResponse | JSONResponse:
        conversation_id = req.conversation_id or str(uuid.uuid4())
        try:
            result = await agent.ask(req.message, conversation_id, identity)
        except AgentRejectedError as e:
            return JSONResponse(status_code=422, content={"detail": str(e), "code": POLICY_BLOCKED})
        except AgentTimeoutError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except AgentUnavailableError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        response.headers.update(AI_HEADER)
        return ChatResponse(
            answer=result.text, conversation_id=conversation_id, provenance=result.provenance
        )

    @app.post("/chat/stream")
    async def chat_stream(
        req: ChatRequest,
        identity: Identity = Depends(get_identity),  # noqa: B008
    ) -> StreamingResponse:
        conversation_id = req.conversation_id or str(uuid.uuid4())

        async def events() -> AsyncIterator[str]:
            try:
                async for event in agent.stream(req.message, conversation_id, identity):
                    if event.kind == "answer":
                        provenance = event.provenance
                        yield _sse(
                            "answer",
                            {
                                "text": event.text,
                                "ai_generated": True,
                                "provenance": provenance.model_dump(mode="json")
                                if provenance
                                else None,
                            },
                        )
                    else:
                        yield _sse(event.kind, {"text": event.text})
                yield _sse("done", {"conversation_id": conversation_id})
            except AgentRejectedError as e:
                yield _sse("error", {"status": 422, "detail": str(e), "code": POLICY_BLOCKED})
            except AgentTimeoutError as e:
                yield _sse("error", {"status": 504, "detail": str(e)})
            except AgentUnavailableError as e:
                yield _sse("error", {"status": 502, "detail": str(e)})

        return StreamingResponse(events(), media_type="text/event-stream", headers=AI_HEADER)

    @app.post(
        "/export",
        response_class=Response,
        responses={
            200: {
                "description": "The answer as a file, labelled AI-generated",
                "content": {media: {} for media in MEDIA_TYPES.values()},
            },
            400: {"description": "The provenance does not match the answer (provenance_invalid)"},
        },
    )
    async def export_answer(
        req: ExportRequest,
        identity: Identity = Depends(get_identity),  # noqa: B008
    ) -> Response:
        verification = "missing"
        if req.provenance is not None:
            result = verify(req.provenance, req.answer, settings.provenance_public_key)
            if not result.ok:
                logger.warning(
                    "Export refused for %s/%s, provenance %s: %s",
                    identity.tenant_id,
                    identity.user_id,
                    req.provenance.id,
                    result.reason,
                )
                return JSONResponse(
                    status_code=400,
                    content={"detail": "Provenance check failed", "code": PROVENANCE_INVALID},
                )
            verification = result.status
        file = await run_in_threadpool(
            export, req.answer, req.provenance, req.format, verification, req.title
        )
        return Response(
            content=file.content,
            media_type=file.media_type,
            headers={
                **AI_HEADER,
                "Content-Disposition": f'attachment; filename="{file.filename}"',
            },
        )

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
