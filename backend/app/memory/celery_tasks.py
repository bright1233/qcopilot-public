"""Asynchronous memory extraction and embedding tasks."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import get_settings
from app.db.models.agent import Message
from app.memory.extractor import MemoryCandidateExtractor
from app.memory.release import MemoryReleaseGate
from app.memory.service import memory_repository
from app.memory.vector import MemoryVectorService
from app.platform.jobs.celery_app import celery_app
from app.repositories.postgres import PostgresRepository


@celery_app.task(
    bind=True,
    name="qcopilot.memory.extract",
    acks_late=True,
    reject_on_worker_lost=True,
    track_started=True,
)
def memory_extract_task(
    _task: Any,
    *,
    project_id: str,
    user_id: str,
    message_id: str | None = None,
    message: str | None = None,
    conversation_id: str | None = None,
    task_id: str | None = None,
    evidence_refs: list[str] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    release_gate = MemoryReleaseGate(settings)
    if not release_gate.candidate_enabled(project_id):
        return {"task_id": task_id, "candidate_count": 0, "candidates": [], "status": "disabled"}
    if message_id:
        task_repository = PostgresRepository(settings.database_url, settings=settings)
        with task_repository.session_factory() as session:
            source_message = session.get(Message, message_id)
            message = source_message.content if source_message is not None else None
    if not message:
        return {"task_id": task_id, "candidate_count": 0, "candidates": [], "status": "missing"}
    extractor = MemoryCandidateExtractor(
        memory_repository,
        enabled=True,
    )
    rows = extractor.extract_and_store(
        message=message,
        project_id=project_id,
        user_id=user_id,
        conversation_id=conversation_id,
        task_id=task_id,
        evidence_refs=evidence_refs or [],
    )
    return {"task_id": task_id, "candidate_count": len(rows), "candidates": rows}


@celery_app.task(name="qcopilot.memory.embed")
def memory_embed_task(*, memory_id: str) -> dict[str, Any]:
    settings = get_settings()
    service = MemoryVectorService(memory_repository, settings=settings)
    return asyncio.run(service.index_record(memory_id))


__all__ = ["memory_embed_task", "memory_extract_task"]
