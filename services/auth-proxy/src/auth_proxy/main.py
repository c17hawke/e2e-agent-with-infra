"""Auth proxy in front of the backend. Run with ``uv run auth-proxy`` (port 8000).

For ``POST /chat``, ``POST /chat/stream`` and ``POST /export`` it:
1. verifies the ``Authorization: Bearer <JWT>`` (401 with a generic message if it fails),
2. drops any client copies of ``X-Tenant-Id`` / ``X-User-Id`` / ``X-Proxy-Secret``,
3. sets them from the token's claims (and the shared ``TRUSTED_PROXY_SECRET``),
4. relays the request to the backend and streams the answer back unchanged (SSE and export
   files included, with their ``Content-Type``, ``Content-Disposition`` and ``X-AI-Generated``).

``GET /health`` is answered here. Every other path is 404: only the chat API is exposed.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from auth_proxy.auth import AuthError, TokenVerifier
from auth_proxy.config import Settings, get_settings

logger = logging.getLogger(__name__)

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
# Never forwarded from the client: identity is ours to set; the token stays at the edge.
STRIPPED_REQUEST = HOP_BY_HOP | {
    "host",
    "content-length",
    "authorization",
    "x-tenant-id",
    "x-user-id",
    "x-proxy-secret",
}
FORWARDED_PATHS = ("/chat", "/chat/stream", "/export")


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": "Not authenticated"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def create_app(
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    verifier: TokenVerifier | None = None,
) -> FastAPI:
    """Build the app. ``transport`` (the upstream) and ``verifier`` are injectable for tests."""
    settings = settings or get_settings()
    verifier = verifier or TokenVerifier(settings)
    if not verifier.configured:
        logger.error("No AUTH_JWKS_URL or AUTH_JWT_SECRET: every chat request will get 503")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.upstream = httpx.AsyncClient(
            base_url=settings.upstream_url,
            transport=transport,
            timeout=httpx.Timeout(settings.request_timeout, connect=5.0),
        )
        try:
            yield
        finally:
            await app.state.upstream.aclose()

    app = FastAPI(title="Auth proxy", lifespan=lifespan)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "Accept"],
            expose_headers=["Content-Disposition", "X-AI-Generated"],
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    async def forward(request: Request):
        if not verifier.configured:
            return JSONResponse(status_code=503, content={"detail": "Auth is not configured"})
        try:
            identity = verifier.verify(request.headers.get("authorization"))
        except AuthError as e:
            logger.info("Rejected %s: %s", request.url.path, e)
            return _unauthorized()

        headers = {k: v for k, v in request.headers.items() if k.lower() not in STRIPPED_REQUEST}
        headers["X-Tenant-Id"] = identity.tenant_id
        headers["X-User-Id"] = identity.user_id
        if settings.trusted_proxy_secret:
            headers["X-Proxy-Secret"] = settings.trusted_proxy_secret
        if request.client:
            headers["X-Forwarded-For"] = request.client.host

        client: httpx.AsyncClient = request.app.state.upstream
        upstream_request = client.build_request(
            "POST", request.url.path, content=await request.body(), headers=headers
        )
        try:
            upstream = await client.send(upstream_request, stream=True)
        except httpx.TimeoutException:
            return JSONResponse(status_code=504, content={"detail": "Backend timed out"})
        except httpx.HTTPError:
            logger.warning("Backend unreachable", exc_info=True)
            return JSONResponse(status_code=502, content={"detail": "Backend unavailable"})

        response_headers = {
            k: v for k, v in upstream.headers.items() if k.lower() not in HOP_BY_HOP
        }
        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=response_headers,
            background=BackgroundTask(upstream.aclose),
        )

    for path in FORWARDED_PATHS:
        app.add_api_route(path, forward, methods=["POST"], include_in_schema=True)

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(format="%(levelname)s %(name)s: %(message)s", level=logging.WARNING)
    logging.getLogger("auth_proxy").setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    uvicorn.run(
        create_app(),
        host=os.environ.get("AUTH_PROXY_HOST", "0.0.0.0"),
        port=int(os.environ.get("AUTH_PROXY_LISTEN_PORT", "8000")),
    )


if __name__ == "__main__":
    main()
