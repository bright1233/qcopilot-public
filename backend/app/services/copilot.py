import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import uuid4

from app.agent.orchestrator import copilot_orchestrator
from app.repositories.base import AgentRepository
from app.schemas.models import ChatRequest


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()


def _frame(event: str, task_id: str, conversation_id: str, sequence: int, payload: dict) -> str:
    envelope = {
        "event": event,
        "task_id": task_id,
        "conversation_id": conversation_id,
        "timestamp": _timestamp(),
        "sequence": sequence,
        "event_id": f"{task_id}:{sequence}",
        "data": payload,
    }
    return f"event: {event}\ndata: {json.dumps(envelope, ensure_ascii=False)}\n\n"


async def stream_copilot(
    payload: ChatRequest, repository: AgentRepository
) -> AsyncGenerator[str, None]:
    conversation_id = payload.conversation_id or f"conv_{uuid4().hex[:12]}"
    payload = payload.model_copy(update={"conversation_id": conversation_id})
    task_id: str | None = None
    async for event in copilot_orchestrator.stream(payload, repository):
        if task_id is None:
            task_id = event.data.get("task", {}).get("id") or event.data.get("task_id")
        if task_id is None:
            continue
        sequence = event.sequence or repository.record_event(task_id, event.event, event.data)
        yield _frame(event.event, task_id, conversation_id, sequence, event.data)


async def stream_resume_copilot(
    task_id: str,
    approved: bool,
    repository: AgentRepository,
    confirmation_id: str | None = None,
    comment: str = "",
) -> AsyncGenerator[str, None]:
    run = copilot_orchestrator.runs.get(task_id)
    if run is None:
        restored = repository.load_agent_run(task_id)
        if restored:
            conversation_id = restored.get("conversation_id") or f"conv_{uuid4().hex[:12]}"
        else:
            conversation_id = f"conv_{uuid4().hex[:12]}"
    else:
        conversation_id = run.state.get("conversation_id") or f"conv_{uuid4().hex[:12]}"
    async for event in copilot_orchestrator.resume(
        task_id, approved, repository, confirmation_id=confirmation_id, comment=comment
    ):
        sequence = event.sequence or repository.record_event(task_id, event.event, event.data)
        yield _frame(event.event, task_id, conversation_id, sequence, event.data)


async def stream_retry_copilot(
    task_id: str, repository: AgentRepository
) -> AsyncGenerator[str, None]:
    restored = repository.load_agent_run(task_id)
    conversation_id = (restored or {}).get("conversation_id") or f"conv_{uuid4().hex[:12]}"
    async for event in copilot_orchestrator.retry_stream(task_id, repository):
        sequence = event.sequence or repository.record_event(task_id, event.event, event.data)
        yield _frame(event.event, task_id, conversation_id, sequence, event.data)
