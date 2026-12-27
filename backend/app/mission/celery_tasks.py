from __future__ import annotations

import asyncio
import logging
import socket
from typing import Any

from app.core.config import Settings, get_settings
from app.mission.agents import AgentRegistry
from app.mission.projection import project_copilot_mission
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor
from app.platform.jobs.celery_app import celery_app
from app.runtime.registry import WorkerCapabilityRegistry
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext

logger = logging.getLogger(__name__)


def _project_copilot_safely(repository: MissionRepository, run_id: str, settings: Settings) -> None:
    """Never turn a completed Mission into a failed one because projection is down."""

    try:
        project_copilot_mission(repository, run_id, settings=settings)
    except Exception as exc:  # projection is recoverable from Mission events
        logger.exception("mission_copilot_projection_failed run_id=%s", run_id)
        try:
            repository.record_event(
                run_id,
                "mission.task.projection_failed",
                {"error_code": type(exc).__name__},
            )
        except Exception:
            logger.exception("mission_projection_failure_event_failed run_id=%s", run_id)


def _repository(settings: Settings | None = None) -> MissionRepository:
    runtime_settings = settings or get_settings()
    if not runtime_settings.database_url.startswith("postgresql"):
        raise RuntimeError("Mission Worker requires PostgreSQL persistence")
    repository = MissionRepository(runtime_settings.database_url)
    repository.check_connection()
    return repository


@celery_app.task(name="qcopilot.mission.health")
def mission_health_task() -> dict[str, Any]:
    """Trusted startup/heartbeat probe for the platform Mission route."""

    settings = get_settings()
    return {
        "worker_name": socket.gethostname(),
        "queue": settings.celery_default_queue,
        "mission_runtime": True,
        "scheduler": True,
        "delegation": True,
        "postgres_required": True,
    }


@celery_app.task(name="qcopilot.mission.capability_probe")
def mission_capability_probe_task(required_capabilities: list[str]) -> dict[str, Any]:
    """Expose a real in-worker probe for diagnostics and recovery tests."""

    snapshot = WorkerCapabilityRegistry(celery_app).probe(
        force=True,
        capability_ids=set(required_capabilities),
    )
    return {
        "required_capabilities": required_capabilities,
        "workers": [item.model_dump(mode="json") for item in snapshot.workers],
        "capabilities": [item.model_dump(mode="json") for item in snapshot.capabilities],
        "checked_at": snapshot.checked_at.isoformat(),
    }


def _trusted_context_payload(
    context: dict[str, Any], permission_snapshot: dict[str, Any], task_id: str
) -> dict[str, Any]:
    """Build the worker context from the server-generated permission snapshot."""

    payload = dict(context)
    payload["task_id"] = context.get("task_id") or task_id
    payload["user_id"] = permission_snapshot.get("user_id") or context.get("user_id")
    payload["project_id"] = permission_snapshot.get("project_id") or context.get("project_id")
    permissions = permission_snapshot.get("permissions", [])
    payload["permissions"] = (
        [str(item) for item in permissions] if isinstance(permissions, list) else []
    )
    return payload


@celery_app.task(
    bind=True,
    name="qcopilot.mission.schedule",
    acks_late=True,
    reject_on_worker_lost=True,
    track_started=True,
)
def schedule_mission(
    task: Any,
    *,
    run_id: str,
    calls_by_step: dict[str, list[dict[str, Any]]],
    context: dict[str, Any],
    permission_snapshot: dict[str, Any],
    input_refs_by_step: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Run only Mission scheduling and structured delegation.

    Heavy work remains behind the existing data/RAG/Workflow/Report/MCP Tool
    Contracts and their dedicated runtimes.  Celery message arguments are
    JSON-only so RabbitMQ redelivery can recover a task after worker loss.
    """

    settings = get_settings()
    repository = _repository(settings)
    repository.record_event(
        run_id,
        "mission.worker.started",
        {"task_id": task.request.id, "worker_name": socket.gethostname()},
    )
    try:
        registry = build_default_registry(settings=settings)
        supervisor = MissionSupervisor(
            repository, registry, AgentRegistry.default(), settings=settings
        )
        calls = {
            step_id: [AgentToolCall.model_validate(item) for item in values]
            for step_id, values in calls_by_step.items()
        }
        tool_context = ToolContext.model_validate(
            _trusted_context_payload(context, permission_snapshot, task.request.id)
        )
        result = asyncio.run(
            supervisor.run(
                run_id,
                calls_by_step=calls,
                context=tool_context,
                permission_snapshot=permission_snapshot,
                input_refs_by_step=input_refs_by_step,
            )
        )
        repository.record_event(
            run_id,
            "mission.worker.completed",
            {"task_id": task.request.id, "status": result["run"]["status"]},
        )
        _project_copilot_safely(repository, run_id, settings)
        return {"run_id": run_id, "status": result["run"]["status"], "task_id": task.request.id}
    except Exception as exc:
        repository.update_run_status(
            run_id,
            "failed",
            error_code=type(exc).__name__,
            error_message=str(exc),
        )
        repository.record_event(
            run_id,
            "mission.worker.failed",
            {"task_id": task.request.id, "error_code": type(exc).__name__},
        )
        _project_copilot_safely(repository, run_id, settings)
        raise
