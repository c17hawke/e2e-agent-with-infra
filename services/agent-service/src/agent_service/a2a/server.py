"""A2A agent service: serves the orchestrator over JSON-RPC.

Run with ``uv run agent-service``. The agent card is at ``/.well-known/agent-card.json``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from agent_service.a2a.executor import OrchestratorExecutor

RPC_PATH = "/a2a/jsonrpc/"


def build_agent_card(public_url: str) -> AgentCard:
    return AgentCard(
        name="Nimbus Assistant",
        description=(
            "Answers questions about the Nimbus knowledge base (RAG over pgvector) "
            "and searches the web for everything else."
        ),
        version="0.1.0",
        supported_interfaces=[
            AgentInterface(
                protocol_binding="JSONRPC",
                protocol_version="1.0",
                url=public_url.rstrip("/") + RPC_PATH,
            )
        ],
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(streaming=True),
        skills=[
            AgentSkill(
                id="knowledge_base",
                name="Knowledge base Q&A",
                description="Answer questions from the Nimbus documentation.",
                tags=["rag", "docs"],
                examples=["Who is the CEO of Nimbus?"],
            ),
            AgentSkill(
                id="web_search",
                name="Web search",
                description="Search the web for current information.",
                tags=["web", "search"],
                examples=["What is the latest version of Python?"],
            ),
        ],
    )


async def _health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def build_app(agent=None, public_url: str | None = None) -> Starlette:
    """Build the ASGI app. ``agent`` is injectable; by default the real orchestrator, built at
    startup with the configured checkpointer (``CHECKPOINT_BACKEND``), closed at shutdown."""
    if public_url is None:
        public_url = os.environ.get("A2A_PUBLIC_URL", "http://localhost:9999")
    executor = OrchestratorExecutor(agent)

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        if agent is not None:
            yield
            return
        from agent_service.agents.orchestrator import build_orchestrator
        from agent_service.checkpointer import open_checkpointer

        async with open_checkpointer() as checkpointer:
            executor.agent = build_orchestrator(checkpointer=checkpointer)
            yield

    card = build_agent_card(public_url)
    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    routes = [Route("/health", _health)]
    routes += create_agent_card_routes(card)
    routes += create_jsonrpc_routes(handler, rpc_url=RPC_PATH)
    return Starlette(routes=routes, lifespan=lifespan)


def main() -> None:
    import uvicorn

    # Our own loggers (agent_service.*) at LOG_LEVEL (default INFO), e.g. the per-run identity
    # line; libraries stay at WARNING.
    logging.basicConfig(format="%(levelname)s %(name)s: %(message)s", level=logging.WARNING)
    logging.getLogger("agent_service").setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    uvicorn.run(
        build_app(),
        host=os.environ.get("A2A_HOST", "0.0.0.0"),
        port=int(os.environ.get("A2A_PORT", "9999")),
    )


if __name__ == "__main__":
    main()
