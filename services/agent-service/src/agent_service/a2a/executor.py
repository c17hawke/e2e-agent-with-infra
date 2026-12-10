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

from agent_service.llm import message_text

logger = logging.getLogger(__name__)


class OrchestratorExecutor(AgentExecutor):
    """Maps one A2A request to one orchestrator run.

    The A2A ``context_id`` becomes the LangGraph ``thread_id``, so calls that share a
    context share conversation memory (via the agent's checkpointer).
    """

    def __init__(self, agent) -> None:
        self._agent = agent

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

        await status(TaskState.TASK_STATE_WORKING, "Thinking...")
        try:
            final = ""
            async for update in self._agent.astream(
                {"messages": [{"role": "user", "content": question}]},
                config={"configurable": {"thread_id": task.context_id}},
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
        except Exception:
            logger.exception("Orchestrator run failed")
            await status(TaskState.TASK_STATE_FAILED, "The agent failed to answer. Try again.")
            return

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
