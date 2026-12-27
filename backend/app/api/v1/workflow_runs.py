import hashlib
import mimetypes

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.core.exceptions import PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import has_global_project_read_access, has_project_read_access
from app.platform.runs import resolve_event_cursor
from app.repositories.factory import governance_repository
from app.workflow.service import workflow_service
from app.workflow.worker import WorkerUnavailable

router = APIRouter()


def _authorize_run(request: Request, run) -> None:
    user = getattr(request.state, "current_user", None)
    if user and not has_project_read_access(user, run.project_id):
        raise PermissionDeniedError(detail={"project_id": run.project_id})


@router.get("", response_model=ApiEnvelope[list[dict]], summary="List workflow runs")
async def list_runs(request: Request, project_id: str | None = None):
    user = getattr(request.state, "current_user", None)
    if project_id and user and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if project_id is None and user and not has_global_project_read_access(user):
        project_ids = set(governance_repository.list_project_ids_for_user(user["id"]))
        runs = [item for item in workflow_service.list_runs(None) if item.project_id in project_ids]
        return success(request, [_run_payload(item) for item in runs])
    runs = workflow_service.list_runs(project_id)
    return success(request, [_run_payload(item) for item in runs])


@router.get("/{run_id}", response_model=ApiEnvelope[dict], summary="Get workflow run")
async def get_run(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    return success(request, _run_payload(run))


@router.post("/{run_id}/cancel", response_model=ApiEnvelope[dict], summary="Cancel workflow run")
async def cancel_run(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    try:
        run = workflow_service.cancel(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="workflow run not found") from exc
    return success(request, _run_payload(run), "workflow cancellation requested")


@router.post("/{run_id}/pause", response_model=ApiEnvelope[dict], summary="Pause workflow run")
async def pause_run(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    try:
        run = workflow_service.pause(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="workflow run not found") from exc
    return success(request, _run_payload(run), "workflow run paused")


@router.post("/{run_id}/resume", response_model=ApiEnvelope[dict], summary="Resume workflow run")
async def resume_run(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    try:
        run = workflow_service.resume(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="workflow run not found") from exc
    except WorkerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return success(request, _run_payload(run), "workflow run resumed")


@router.post("/{run_id}/confirm", response_model=ApiEnvelope[dict], summary="Confirm workflow run")
async def confirm_run(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    try:
        run = workflow_service.confirm(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="workflow run not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return success(request, _run_payload(run), "workflow run confirmed")


@router.get("/{run_id}/nodes", response_model=ApiEnvelope[dict], summary="List workflow node runs")
async def list_nodes(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    return success(
        request,
        {
            "run_id": run_id,
            "nodes": run.node_statuses,
            "executor": run.executor,
            "worker_task_id": run.worker_task_id,
            "worker_name": run.worker_name,
        },
    )


@router.get("/{run_id}/events", response_model=ApiEnvelope[dict], summary="Replay workflow events")
async def list_events(run_id: str, request: Request, after_sequence: int = Query(0, ge=0)):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    try:
        events = workflow_service.list_events(run_id, resolve_event_cursor(request, after_sequence))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="workflow run not found") from exc
    return success(request, {"run_id": run_id, "items": events})


@router.get(
    "/{run_id}/artifacts", response_model=ApiEnvelope[dict], summary="List workflow artifacts"
)
async def list_artifacts(run_id: str, request: Request):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)
    return success(
        request,
        {
            "run_id": run_id,
            "artifacts": run.artifacts,
            "layers": [item.model_dump() for item in run.layers],
        },
    )


@router.get(
    "/{run_id}/artifacts/{artifact_id}/download",
    response_class=FileResponse,
    summary="Download a project-scoped workflow artifact",
)
async def download_artifact(run_id: str, artifact_id: str, request: Request):
    """Serve only a durable artifact owned by the authorized workflow project."""

    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    _authorize_run(request, run)

    artifact = next(
        (item for item in run.artifacts.values() if item.get("id") == artifact_id),
        None,
    )
    if workflow_service.persistence is not None:
        durable = workflow_service.persistence.get_artifact(artifact_id, project_id=run.project_id)
        if durable is None:
            raise HTTPException(status_code=404, detail="workflow artifact not found")
        artifact = {**durable, **(artifact or {})}
    if artifact is None or artifact.get("storage_uri") != f"artifact://{artifact_id}":
        raise HTTPException(status_code=404, detail="workflow artifact not found")

    try:
        path = workflow_service.artifact_store.path_for_external(artifact_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail="workflow artifact file is missing") from exc

    metadata = artifact.get("metadata") or {}
    expected_checksum = artifact.get("checksum") or metadata.get("checksum")
    if expected_checksum:
        actual_checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_checksum != expected_checksum:
            raise HTTPException(status_code=409, detail="workflow artifact integrity check failed")

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        filename=path.name,
        headers={"X-Artifact-Id": artifact_id},
    )


def _mutate_run(run_id: str, request: Request, status: str):
    run = workflow_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    run.status = status
    run.events.append({"event_type": f"workflow.{status}", "data": {"run_id": run_id}})
    return success(request, _run_payload(run), "workflow run updated")


def _run_payload(run) -> dict:
    return {
        "run_id": run.id,
        "workflow_id": run.definition.workflow_id,
        "workflow_version": run.definition.version,
        "project_id": run.project_id,
        "status": run.status,
        "progress": run.progress,
        "node_statuses": run.node_statuses,
        "artifacts": run.artifacts,
        "layers": [item.model_dump() for item in run.layers],
        "events": run.events,
        "error": run.error,
        "executor": run.executor,
        "worker_task_id": run.worker_task_id,
        "worker_name": run.worker_name,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "duration_ms": run.duration_ms,
    }
