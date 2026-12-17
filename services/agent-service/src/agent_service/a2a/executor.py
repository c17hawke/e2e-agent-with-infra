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
from langchain_core.messages import AIMessage, RemoveMessage

from agent_service.config import get_memory_settings
from agent_service.context import AgentContext, InvalidIdentityError
from agent_service.guardrails import REFUSAL, guardrail_block_reason
from agent_service.llm import message_text
from agent_service.provenance import ProvenanceSigner
from agent_service.tracing import trace_run

logger = logging.getLogger(__name__)


async def _message_ids(agent, config: dict) -> set[str] | None:
    """Ids of the messages already in the thread, or None if the agent keeps no state."""
    if not hasattr(agent, "aget_state"):
        return None
    try:
        state = await agent.aget_state(config)
    except Exception:  # no checkpointer, or it is unavailable: nothing to roll back
        return None
    return {m.id for m in (state.values or {}).get("messages", []) if m.id}


async def _rollback_turn(agent, config: dict, before: set[str] | None) -> None:
    """Drop the messages a blocked turn added to the thread.

    The checkpointer saves the user's message before the model call that the guardrail
    rejects. If it stayed, every later turn would resend it and be blocked again.
    """
    if before is None:
        return
    try:
        state = await agent.aget_state(config)
        added = [
            m.id for m in (state.values or {}).get("messages", []) if m.id and m.id not in before
        ]
        if added:
            await agent.aupdate_state(config, {"messages": [RemoveMessage(id=i) for i in added]})
    except Exception:
        logger.warning("Could not roll back the blocked turn", exc_info=True)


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

    The answer artifact's metadata carries ``{"provenance": <record>, "ai_generated": True}``
    (see ``provenance.py``), signed by ``signer`` (default: ``ProvenanceSigner.from_env()``).
    """

    def __init__(
        self,
        agent=None,
        trace=trace_run,
        defaults: tuple[str, str] | None = None,
        signer: ProvenanceSigner | None = None,
    ):
        self.agent = agent
        self._trace = trace  # injectable: tests pass a fake to check what is traced
        if defaults is None:
            s = get_memory_settings()
            defaults = (s.default_tenant_id, s.default_user_id)
        self._defaults = defaults
        self._signer = signer if signer is not None else ProvenanceSigner.from_env()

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
        # Ids only (no content). "metadata=no" means the caller (or the A2A gateway) sent no
        # identity and the DEFAULT_* fallback is in use.
        logger.info(
            "run identity tenant=%s user=%s context=%s metadata=%s",
            ctx.tenant_id,
            ctx.user_id,
            task.context_id,
            "yes" if metadata.get("tenant_id") or metadata.get("user_id") else "no",
        )

        await status(TaskState.TASK_STATE_WORKING, "Thinking...")
        thread = {"configurable": {"thread_id": ctx.thread_id(task.context_id)}}
        before = await _message_ids(self.agent, thread)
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
                        **thread,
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
                reason = guardrail_block_reason(e)
                if reason is not None:
                    # Policy block: the reason goes to logs and the trace, never to the user.
                    logger.warning("Run blocked by guardrail: %s", reason)
                    run.set_blocked(reason)
                    await _rollback_turn(self.agent, thread, before)
                    await status(TaskState.TASK_STATE_REJECTED, REFUSAL)
                    return
                logger.exception("Orchestrator run failed")
                run.set_error(f"{type(e).__name__}: {e}")
                await status(TaskState.TASK_STATE_FAILED, "The agent failed to answer. Try again.")
                return
            run.set_output(final)
            answer = final or "(no answer)"
            event = new_text_artifact_update_event(name="answer", text=answer, **ids)
            record = self._provenance(answer, task.context_id, run)
            if record is not None:
                # A protobuf Struct: None becomes JSON null, numbers become floats.
                event.artifact.metadata.update({"provenance": record, "ai_generated": True})
                run.set_provenance(record)

        await event_queue.enqueue_event(event)
        await status(TaskState.TASK_STATE_COMPLETED, "Done")

    def _provenance(self, answer: str, context_id: str, run) -> dict | None:
        """The provenance record for ``answer``; None (answer sent without it) if it fails."""
        try:
            return self._signer.record(
                answer, context_id=context_id, trace_id=getattr(run, "trace_id", None)
            )
        except Exception:
            logger.warning("Could not build the provenance record", exc_info=True)
            return None

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await event_queue.enqueue_event(
            new_text_status_update_event(
                task_id=context.task_id,
                context_id=context.context_id,
                state=TaskState.TASK_STATE_CANCELED,
                text="Canceled",
            )
        )
