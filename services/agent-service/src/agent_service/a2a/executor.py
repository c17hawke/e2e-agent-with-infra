"""A2A AgentExecutor that runs the orchestrator and reports progress as task events."""

from __future__ import annotations

import logging

from a2a.helpers import (
    get_message_text,
    new_task_from_user_message,
    new_text_artifact_update_event,
    new_text_status_update_event,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import TaskState
from langchain_core.messages import AIMessage

from agent_service.config import get_memory_settings
from agent_service.context import AgentContext, InvalidIdentityError
from agent_service.llm import message_text
from agent_service.tracing import trace_run

logger = logging.getLogger(__name__)


class OrchestratorExecutor(AgentExecutor):
    """Maps one A2A request to one orchestrator run.

    The caller's tenant and user arrive as A2A message metadata (``tenant_id`` / ``user_id``;
    missing ones fall back to ``DEFAULT_TENANT_ID`` / ``DEFAULT_USER_ID``) and become the run's
    ``AgentContext``. The LangGraph ``thread_id`` is ``<tenant>:<user>:<context_id>``, so calls
    that share a context share conversation memory (via the agent's checkpointer) but only for
    the same user. The ``context_id`` is also the Langfuse ``session_id`` (each request is one
    trace, a conversation is one session) and the user is the Langfuse user.

    ``agent`` may be set after construction (``executor.agent = ...``): the server builds it in
    its lifespan, once the checkpointer is open.
    """

    def __init__(self, agent=None, trace=trace_run, defaults: tuple[str, str] | None = None):
        self.agent = agent
        self._trace = trace  # injectable: tests pass a fake to check what is traced
        if defaults is None:
            s = get_memory_settings()
            defaults = (s.default_tenant_id, s.default_user_id)
        self._defaults = defaults

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task or new_task_from_user_message(context.message)
        await event_queue.enqueue_event(task)  # the Task must be the first event
        ids = {"task_id": task.id, "context_id": task.context_id}

        async def status(state: TaskState, text: str) -> None:
            await event_queue.enqueue_event(
                new_text_status_update_event(state=state, text=text, **ids)
            )

        question = get_message_text(context.message).strip() if context.message else ""
        if not question:
            await status(TaskState.TASK_STATE_FAILED, "Empty question.")
            return

        try:
            metadata = dict(context.message.metadata) if context.message else {}
            ctx = AgentContext.from_metadata(metadata, *self._defaults)
        except InvalidIdentityError as e:
            await status(TaskState.TASK_STATE_FAILED, f"Rejected: {e}.")
            return

        await status(TaskState.TASK_STATE_WORKING, "Thinking...")
        with self._trace(
            question,
            session_id=task.context_id,
            user_id=ctx.user_id,
            tags=["a2a", f"tenant:{ctx.tenant_id}"],
        ) as run:
            try:
                final = ""
                async for update in self.agent.astream(
                    {"messages": [{"role": "user", "content": question}]},
                    config={
                        "configurable": {"thread_id": ctx.thread_id(task.context_id)},
                        "callbacks": run.callbacks,
                        "run_name": "orchestrator",
                    },
                    context=ctx,
                    stream_mode="updates",
                ):
                    for node_output in update.values():
                        for msg in (node_output or {}).get("messages", []):
                            if not isinstance(msg, AIMessage):
                                continue
                            if msg.tool_calls:
                                for call in msg.tool_calls:
                                    await status(
                                        TaskState.TASK_STATE_WORKING, f"Calling {call['name']}"
                                    )
                            else:
                                final = message_text(msg)
            except Exception as e:
                logger.exception("Orchestrator run failed")
                run.set_error(f"{type(e).__name__}: {e}")
                await status(TaskState.TASK_STATE_FAILED, "The agent failed to answer. Try again.")
                return
            run.set_output(final)

        await event_queue.enqueue_event(
            new_text_artifact_update_event(name="answer", text=final or "(no answer)", **ids)
        )
        await status(TaskState.TASK_STATE_COMPLETED, "Done")

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await event_queue.enqueue_event(
            new_text_status_update_event(
                task_id=context.task_id,
                context_id=context.context_id,
                state=TaskState.TASK_STATE_CANCELED,
                text="Canceled",
            )
        )
