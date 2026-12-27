from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.agent.router.intent_router import fallback_route
from app.core.config import Settings, get_settings
from app.core.exceptions import PermissionDeniedError, ServiceUnavailableError
from app.core.response import success
from app.core.security import has_project_read_access, has_project_write_access
from app.mission.agents import AgentRegistry
from app.mission.budget import CostLedger
from app.mission.context import MissionContextRepository
from app.mission.events import stream_mission_events
from app.mission.evidence import MissionEvidenceRegistry
from app.mission.resolver import MissionResolver
from app.mission.runtime import MissionRepository
from app.mission.supervisor import MissionSupervisor, SupervisorError
from app.platform.runs import resolve_event_cursor
from app.schemas.mission import (
    MissionCreateRequest,
    MissionEvidencePanelData,
    MissionResolutionRead,
    MissionResolveRequest,
    MissionRetryRequest,
    MissionStartRequest,
)
from app.tools.registry import ToolRegistry, build_default_registry

_TOOL_PERMISSION_REQUIREMENTS: dict[str, set[str]] = {
    "chat.answer": {"copilot.use"},
    "system.final_answer": {"copilot.use"},
    "data.query": {"data.read"},
    "rag.search": {"knowledge.read"},
    "workflow.search": {"workflow.read"},
    "workflow.generate": {"workflow.write"},
    "workflow.execute": {"workflow.execute"},
    "report.search_template": {"report.read"},
    "report.plan": {"report.write"},
    "report.generate": {"report.generate"},
    "report.resume": {"report.generate"},
    "report.export": {"report.write"},
}


def _server_permission_snapshot(
    request: Request,
    project_id: str,
    *,
    registry: ToolRegistry,
) -> dict:
    """Create the effective Mission capability set from authenticated state.

    The request model retains ``permission_snapshot`` for wire compatibility,
    but its contents are never trusted.  The snapshot is generated after the
    project scope check and is persisted with the run for audit/replay.
    """

    user = getattr(request.state, "current_user", None) or {}
    user_id = str(user.get("id") or "system")
    role = str(user.get("role") or "")
    permissions = {str(item) for item in user.get("permissions", []) if str(item)}
    is_admin = "*" in permissions
    allowed_tool_ids: list[str] = []
    allowed_tool_tags: set[str] = set()
    for definition in registry.list(enabled_only=True):
        required = set(definition.permissions)
        if not required:
            required = set(_TOOL_PERMISSION_REQUIREMENTS.get(definition.name, set()))
        if required and not is_admin and not required.intersection(permissions):
            continue
        allowed_tool_ids.append(definition.name)
        allowed_tool_tags.update(definition.tags)
        allowed_tool_tags.add(definition.category)
    allowed_tool_ids.sort()
    payload = {
        "user_id": user_id,
        "project_id": project_id,
        "role": role,
        "permissions": sorted(permissions),
        "allowed_tool_ids": allowed_tool_ids,
        "allowed_tool_tags": sorted(allowed_tool_tags),
    }
    version_source = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {
        **payload,
        "permission_version": hashlib.sha256(version_source).hexdigest()[:24],
        "generated_at": datetime.now(UTC).isoformat(),
    }


def _mission_task_payload(
    run_id: str,
    *,
    calls_by_step: dict,
    context: dict,
    permission_snapshot: dict,
    input_refs_by_step: dict,
) -> dict:
    return {
        "run_id": run_id,
        "calls_by_step": calls_by_step,
        "context": context,
        "permission_snapshot": permission_snapshot,
        "input_refs_by_step": input_refs_by_step,
    }


def _enqueue_mission(
    repository: MissionRepository,
    config: Settings,
    run_id: str,
    *,
    task_payload: dict,
    operation: str,
    resume: bool = False,
) -> str:
    payload_bytes = json.dumps(
        task_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    digest = hashlib.sha256(payload_bytes).hexdigest()[:24]
    return repository.enqueue_runtime(
        run_id,
        payload=task_payload,
        queue=config.celery_default_queue,
        topic="qcopilot.mission.schedule",
        idempotency_key=f"mission.{operation}:{run_id}:{digest}",
        resume=resume,
    )

router = APIRouter()


def _repository(config: Settings | None = None) -> MissionRepository:
    config = config or get_settings()
    repository = MissionRepository(config.database_url)
    if config.is_production_runtime:
        try:
            repository.check_connection()
        except SQLAlchemyError as exc:
            raise ServiceUnavailableError(
                "Mission persistence is unavailable",
                {"repository": config.repository},
            ) from exc
    return repository


def _require_mission_permission(
    request: Request,
    project_id: str,
    *permissions: str,
    project_write: bool = False,
) -> None:
    """Check Mission capability and the project mutation boundary.

    Authentication is attached at the router boundary.  The ``user`` guard
    keeps direct unit calls compatible while production requests always carry
    the authenticated server-side permission set.
    """

    user = getattr(request.state, "current_user", None)
    if user:
        granted = {str(item) for item in user.get("permissions", []) if str(item)}
        if "*" not in granted and not granted.intersection(permissions):
            raise PermissionDeniedError(detail={"permissions": list(permissions)})
        if project_write and not has_project_write_access(user, project_id):
            raise HTTPException(status_code=403, detail="mission project write permission denied")


def _project_scope(request: Request, project_id: str) -> None:
    # Higher Mission capabilities include the ability to inspect the run they
    # create or control, so they also satisfy the read boundary.
    _require_mission_permission(
        request,
        project_id,
        "mission.read",
        "mission.write",
        "mission.execute",
        "mission.manage",
    )
    user = getattr(request.state, "current_user", None)
    if user and not has_project_read_access(user, project_id):
        raise HTTPException(status_code=403, detail="mission project permission denied")
    header_project = request.headers.get("X-Project-Id")
    if header_project and header_project != project_id:
        raise HTTPException(status_code=403, detail="mission project scope denied")


def _run_or_404(repository: MissionRepository, run_id: str, request: Request) -> dict:
    snapshot = repository.get_run_snapshot(run_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="mission run not found")
    _project_scope(request, str(snapshot["mission"]["project_id"]))
    return snapshot


def _validate_runtime_input_scope(runtime_input: dict, project_id: str) -> None:
    """Reject persisted Mission inputs that no longer match the run scope."""

    context = runtime_input.get("context") or {}
    context_project = context.get("project_id")
    if context_project and str(context_project) != project_id:
        raise HTTPException(status_code=403, detail="mission context project scope denied")
    permission_snapshot = runtime_input.get("permission_snapshot") or {}
    permission_project = permission_snapshot.get("project_id")
    if permission_project and str(permission_project) != project_id:
        raise HTTPException(status_code=403, detail="mission permission project scope denied")


@router.post("/resolve", summary="Resolve direct request versus Mission")
async def resolve_mission(payload: MissionResolveRequest, request: Request):
    _project_scope(request, payload.project_id)
    resolution = MissionResolver().resolve(payload.message, route=fallback_route(payload.message))
    return success(request, MissionResolutionRead.from_resolution(resolution))


@router.get("", summary="List Missions")
async def list_missions(request: Request, project_id: str | None = None):
    project_id = project_id or request.headers.get("X-Project-Id")
    if not project_id:
        raise HTTPException(status_code=400, detail="project scope is required")
    _project_scope(request, project_id)
    return success(request, {"items": _repository().list_missions(project_id)})


@router.post("", summary="Create a persistent Mission")
async def create_mission(payload: MissionCreateRequest, request: Request):
    _project_scope(request, payload.plan.project_id)
    _require_mission_permission(
        request,
        payload.plan.project_id,
        "mission.write",
        "mission.manage",
        project_write=True,
    )
    config = get_settings()
    repository = _repository(config)
    mission_id = payload.mission_id or f"mission_{uuid4().hex[:24]}"
    run_id = payload.run_id or f"mission_run_{uuid4().hex[:24]}"
    try:
        supervisor = MissionSupervisor(
            repository,
            build_default_registry(settings=config),
            AgentRegistry.default(),
            settings=config,
        )
        supervisor.submit(
            payload.plan,
            mission_id=mission_id,
            run_id=run_id,
            title=payload.title,
            owner_user_id=(
                str(getattr(request.state, "current_user", {}).get("id"))
                if getattr(request.state, "current_user", None)
                else None
            ),
        )
    except SupervisorError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return success(
        request,
        {"mission_id": mission_id, "run_id": run_id, "status": "running"},
        "mission created",
    )


@router.get("/{mission_id}", summary="Get Mission")
async def get_mission(mission_id: str, request: Request):
    repository = _repository()
    mission = repository.get_mission(mission_id)
    if mission is None:
        raise HTTPException(status_code=404, detail="mission not found")
    _project_scope(request, mission["project_id"])
    return success(request, mission)


@router.post("/runs/{run_id}/start", summary="Start a Mission run")
async def start_mission(run_id: str, payload: MissionStartRequest, request: Request):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    project_id = str(snapshot["mission"]["project_id"])
    _require_mission_permission(
        request, project_id, "mission.execute", "mission.manage", project_write=True
    )
    config = get_settings()
    registry = build_default_registry(settings=config)
    permission_snapshot = _server_permission_snapshot(
        request, project_id, registry=registry
    )
    context = {
        **payload.context,
        "project_id": payload.context.get("project_id") or project_id,
        "task_id": payload.context.get("task_id") or f"mission_task_{uuid4().hex[:16]}",
        "user_id": str(
            (getattr(request.state, "current_user", None) or {}).get("id") or "system"
        ),
    }
    if context["project_id"] != project_id:
        raise HTTPException(status_code=403, detail="mission context project scope denied")
    current_status = str(snapshot["run"]["status"])
    if current_status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail=f"mission run is already {current_status}")
    if snapshot["run"].get("task_id") and current_status in {"queued", "running", "paused"}:
        return success(
            request,
            {
                "run_id": run_id,
                "task_id": snapshot["run"]["task_id"],
                "status": current_status,
                "reused": True,
            },
            "existing mission task reused",
        )
    try:
        task_payload = _mission_task_payload(
            run_id,
            calls_by_step={
                key: [item.model_dump(mode="json") for item in values]
                for key, values in payload.calls_by_step.items()
            },
            context=context,
            permission_snapshot=permission_snapshot,
            input_refs_by_step={
                key: [item.model_dump(mode="json") for item in values]
                for key, values in payload.input_refs_by_step.items()
            },
        )
        task_id = _enqueue_mission(
            repository,
            config,
            run_id,
            task_payload=task_payload,
            operation="start",
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    repository.record_event(run_id, "mission.queued", {"task_id": task_id})
    return success(request, {"run_id": run_id, "task_id": task_id, "status": "queued"})


@router.get("/runs/{run_id}", summary="Get Mission Run")
async def get_mission_run(run_id: str, request: Request):
    return success(request, _run_or_404(_repository(), run_id, request))


@router.post("/runs/{run_id}/pause", summary="Pause Mission")
async def pause_mission(run_id: str, request: Request):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    _require_mission_permission(
        request,
        str(snapshot["mission"]["project_id"]),
        "mission.execute",
        "mission.manage",
        project_write=True,
    )
    repository.pause_run(run_id)
    return success(request, repository.get_run_snapshot(run_id), "mission paused")


@router.post("/runs/{run_id}/resume", summary="Resume Mission")
async def resume_mission(run_id: str, request: Request, payload: MissionStartRequest | None = None):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    _require_mission_permission(
        request,
        str(snapshot["mission"]["project_id"]),
        "mission.execute",
        "mission.manage",
        project_write=True,
    )
    if snapshot["run"]["status"] in {"completed", "cancelled"}:
        raise HTTPException(
            status_code=409, detail=f"mission run is already {snapshot['run']['status']}"
        )
    if snapshot["run"].get("task_id") and snapshot["run"]["status"] in {"queued", "running"}:
        return success(request, snapshot, "existing mission task is still active")
    if snapshot["run"].get("task_id") and any(
        item["status"] == "running" for item in snapshot["steps"].values()
    ):
        # The original Mission task is still inside a child Runtime.  Resume
        # the durable run in place; publishing a second task would duplicate
        # a running external operation.
        repository.resume_run(run_id)
        resumed = repository.get_run_snapshot(run_id) or snapshot
        return success(request, resumed, "existing running Mission task resumed")
    runtime_input = repository.get_runtime_input(run_id)
    if payload is not None:
        project_id = str(snapshot["mission"]["project_id"])
        if payload.context.get("project_id", project_id) != project_id:
            raise HTTPException(status_code=403, detail="mission context project scope denied")
        config = get_settings()
        registry = build_default_registry(settings=config)
        permission_snapshot = _server_permission_snapshot(
            request, project_id, registry=registry
        )
        runtime_input = {
            "calls_by_step": {
                key: [item.model_dump(mode="json") for item in values]
                for key, values in payload.calls_by_step.items()
            },
            "context": {
                **payload.context,
                "project_id": project_id,
                "task_id": payload.context.get("task_id") or f"mission_resume_{uuid4().hex[:16]}",
            },
            "permission_snapshot": permission_snapshot,
            "input_refs_by_step": {
                key: [item.model_dump(mode="json") for item in values]
                for key, values in payload.input_refs_by_step.items()
            },
        }
    if not runtime_input:
        raise HTTPException(status_code=409, detail="mission resume input is not persisted")
    project_id = str(snapshot["mission"]["project_id"])
    _validate_runtime_input_scope(runtime_input, project_id)
    config = get_settings()
    registry = build_default_registry(settings=config)
    permission_snapshot = _server_permission_snapshot(request, project_id, registry=registry)
    runtime_input = {**runtime_input, "permission_snapshot": permission_snapshot}
    try:
        task_id = _enqueue_mission(
            repository,
            config,
            run_id,
            task_payload=_mission_task_payload(
                run_id,
                calls_by_step=runtime_input.get("calls_by_step", {}),
                context=runtime_input.get("context", {}),
                permission_snapshot=permission_snapshot,
                input_refs_by_step=runtime_input.get("input_refs_by_step", {}),
            ),
            operation="resume",
            resume=True,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    repository.record_event(run_id, "mission.resumed", {"task_id": task_id})
    resumed = repository.get_run_snapshot(run_id) or {}
    return success(request, {**resumed, "task_id": task_id}, "mission resumed")


@router.post("/runs/{run_id}/cancel", summary="Cancel Mission")
async def cancel_mission(run_id: str, request: Request):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    _require_mission_permission(
        request,
        str(snapshot["mission"]["project_id"]),
        "mission.execute",
        "mission.manage",
        project_write=True,
    )
    repository.cancel_run(run_id)
    return success(request, repository.get_run_snapshot(run_id), "mission cancellation requested")


@router.post("/runs/{run_id}/retry", summary="Retry failed Mission steps")
async def retry_mission(run_id: str, payload: MissionRetryRequest, request: Request):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    _require_mission_permission(
        request,
        str(snapshot["mission"]["project_id"]),
        "mission.execute",
        "mission.manage",
        project_write=True,
    )
    if snapshot["run"].get("task_id") and snapshot["run"]["status"] in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="mission run is still active")
    runtime_input = repository.get_runtime_input(run_id)
    if not runtime_input:
        raise HTTPException(status_code=409, detail="mission retry input is not persisted")
    project_id = str(snapshot["mission"]["project_id"])
    _validate_runtime_input_scope(runtime_input, project_id)
    config = get_settings()
    registry = build_default_registry(settings=config)
    permission_snapshot = _server_permission_snapshot(request, project_id, registry=registry)
    try:
        task_payload = _mission_task_payload(
            run_id,
            calls_by_step=runtime_input.get("calls_by_step", {}),
            context=runtime_input.get("context", {}),
            permission_snapshot=permission_snapshot,
            input_refs_by_step=runtime_input.get("input_refs_by_step", {}),
        )
        payload_bytes = json.dumps(
            task_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")
        digest = hashlib.sha256(payload_bytes).hexdigest()[:24]
        task_id, reset_steps = repository.enqueue_retry_runtime(
            run_id,
            step_key=payload.step_id,
            payload=task_payload,
            queue=config.celery_default_queue,
            topic="qcopilot.mission.schedule",
            idempotency_key=f"mission.retry:{run_id}:{payload.step_id or 'all'}:{digest}",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    repository.record_event(
        run_id,
        "mission.retry.queued",
        {"task_id": task_id, "step_id": payload.step_id, "reset_steps": reset_steps},
    )
    return success(
        request,
        {"run_id": run_id, "task_id": task_id, "status": "queued", "reset_steps": reset_steps},
        "mission retry queued",
    )


@router.get("/runs/{run_id}/events", summary="Replay Mission Events")
async def list_mission_events(run_id: str, request: Request, after_sequence: int = Query(0, ge=0)):
    repository = _repository()
    _run_or_404(repository, run_id, request)
    cursor = resolve_event_cursor(request, after_sequence)
    return success(
        request,
        {"run_id": run_id, "items": repository.list_events(run_id, cursor)},
    )


@router.get("/runs/{run_id}/events/stream", summary="Stream Mission Events")
async def stream_mission_run_events(
    run_id: str, request: Request, after_sequence: int = Query(0, ge=0)
):
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    cursor = resolve_event_cursor(request, after_sequence)

    def terminal() -> bool:
        current = repository.get_run_snapshot(run_id)
        return bool(current and current["run"]["status"] in {"completed", "failed", "cancelled"})

    return StreamingResponse(
        stream_mission_events(repository, run_id, after_sequence=cursor, terminal=terminal),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Mission-Run-Status": str(snapshot["run"]["status"]),
        },
    )


@router.get("/runs/{run_id}/audit", summary="List Mission Audit")
async def list_mission_audit(run_id: str, request: Request, limit: int = Query(200, ge=1, le=500)):
    repository = _repository()
    _run_or_404(repository, run_id, request)
    return success(
        request,
        {"run_id": run_id, "items": repository.list_audit_events(run_id, limit)},
    )


@router.get("/runs/{run_id}/evidence", summary="Get Mission evidence/context snapshot")
async def get_mission_evidence(run_id: str, request: Request):
    config = get_settings()
    repository = _repository()
    snapshot = _run_or_404(repository, run_id, request)
    project_id = str(snapshot["mission"]["project_id"])
    context_items = MissionContextRepository(config.database_url).list(
        run_id, project_id=project_id
    )
    evidence_registry = MissionEvidenceRegistry(config.database_url)
    evidence = evidence_registry.list_evidence(run_id, project_id=project_id)
    decisions = evidence_registry.list_decisions(run_id, project_id=project_id)
    conflicts = evidence_registry.list_conflicts(run_id, project_id=project_id)
    artifacts = evidence_registry.list_artifacts(run_id, project_id=project_id)
    budget_usage = CostLedger(config.database_url).totals(run_id)
    data = MissionEvidencePanelData(
        run_id=run_id,
        project_id=project_id,
        context_items=[item.model_dump(mode="json") for item in context_items],
        evidence=[item.model_dump(mode="json") for item in evidence],
        decisions=[item.model_dump(mode="json") for item in decisions],
        conflicts=[item.model_dump(mode="json") for item in conflicts],
        artifacts=artifacts,
        budget_usage=budget_usage,
    )
    return success(request, data)
