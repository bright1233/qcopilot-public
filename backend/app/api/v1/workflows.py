from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, PermissionDeniedError, ServiceUnavailableError
from app.core.response import ApiEnvelope, success
from app.core.security import (
    get_current_user,
    has_global_project_read_access,
    has_project_access,
    has_project_read_access,
)
from app.repositories.factory import governance_repository
from app.repositories.mock import mock_repository
from app.schemas.models import ExecuteWorkflowRequest, TaskRead, WorkflowListData, WorkflowRead
from app.workflow.service import workflow_service

router = APIRouter()


def _ensure_workflow_runtime() -> None:
    # Keep the API boundary compatible with lightweight service stubs used by
    # integrations/tests while the real service owns its injected settings.
    runtime_settings = getattr(workflow_service, "settings", None) or get_settings()
    if runtime_settings.is_production_runtime and workflow_service.persistence is None:
        raise ServiceUnavailableError(
            "production workflow service requires PostgreSQL persistence",
            {"repository": "memory"},
        )


@router.get("", response_model=ApiEnvelope[WorkflowListData], summary="List workflows")
async def list_workflows(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(default=None, min_length=1, max_length=64),
    include_archived: bool = Query(False),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if workflow_service.persistence:
        if project_id:
            records = workflow_service.list_records(
                project_id, include_archived=include_archived
            )
        elif has_global_project_read_access(user):
            records = workflow_service.list_records(include_archived=include_archived)
        else:
            project_ids = governance_repository.list_project_ids_for_user(user["id"])
            records = [
                record
                for project_id in project_ids
                for record in workflow_service.list_records(
                    project_id, include_archived=include_archived
                )
            ]
        items = [_workflow_payload(record) for record in records]
    else:
        items = [
            {**item, "project_id": item.get("project_id", "project_001")}
            for item in mock_repository.list_workflows()
            if (project_id is None or str(item.get("project_id", "project_001")) == project_id)
            and has_project_read_access(user, str(item.get("project_id", "project_001")))
        ]
    start = (page - 1) * page_size
    values = [WorkflowRead.model_validate(item) for item in items[start : start + page_size]]
    return success(
        request, WorkflowListData(items=values, total=len(items), page=page, page_size=page_size)
    )


@router.get(
    "/{workflow_id}", response_model=ApiEnvelope[WorkflowRead], summary="Get workflow detail"
)
async def get_workflow(
    workflow_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    if workflow_service.persistence:
        record = workflow_service.get_record(workflow_id)
        item = _workflow_payload(record) if record else None
    else:
        item = mock_repository.get_workflow(workflow_id)
        if item is not None:
            item = {**item, "project_id": item.get("project_id", "project_001")}
    if not item:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    project_id = item.get("project_id") or (
        workflow_service.get(workflow_id).project_id if workflow_service.get(workflow_id) else None
    )
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    return success(request, WorkflowRead.model_validate(item))


@router.delete("/{workflow_id}", summary="Archive workflow")
async def archive_workflow(
    workflow_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    record = workflow_service.get_record(workflow_id) if workflow_service.persistence else None
    if record and not has_project_access(user, record["definition"].project_id):
        raise PermissionDeniedError(detail={"project_id": record["definition"].project_id})
    if workflow_service.persistence:
        archived = workflow_service.archive(workflow_id)
    else:
        archived = bool(mock_repository.get_workflow(workflow_id))
    if not archived:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    return success(request, {"id": workflow_id, "status": "archived"}, "workflow archived")


@router.post(
    "/{workflow_id}/copy", response_model=ApiEnvelope[WorkflowRead], summary="Copy workflow"
)
async def copy_workflow(
    workflow_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    record = workflow_service.get_record(workflow_id)
    if record is None:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    if not has_project_access(user, record["definition"].project_id):
        raise PermissionDeniedError(detail={"project_id": record["definition"].project_id})
    copied = workflow_service.copy(workflow_id, created_by=user["id"])
    if copied is None:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    return success(
        request,
        WorkflowRead.model_validate(
            _workflow_payload(
                {"definition": copied, "status": "draft", "version": copied.version}
            )
        ),
        "workflow copied",
    )


@router.post(
    "/{workflow_id}/publish", response_model=ApiEnvelope[WorkflowRead], summary="Publish workflow"
)
async def publish_workflow(
    workflow_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    record = workflow_service.get_record(workflow_id)
    if record is None:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    if not has_project_access(user, record["definition"].project_id):
        raise PermissionDeniedError(detail={"project_id": record["definition"].project_id})
    try:
        published = workflow_service.publish(workflow_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if published is None:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    return success(
        request,
        WorkflowRead.model_validate(
            _workflow_payload(
                {"definition": published, "status": "published", "version": published.version}
            )
        ),
        "workflow published",
    )


@router.post(
    "/{workflow_id}/restore", response_model=ApiEnvelope[WorkflowRead], summary="Restore workflow"
)
async def restore_workflow(
    workflow_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    record = workflow_service.get_record(workflow_id, include_archived=True)
    if record is None:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    if not has_project_access(user, record["definition"].project_id):
        raise PermissionDeniedError(detail={"project_id": record["definition"].project_id})
    restored = workflow_service.restore(workflow_id)
    if restored is None:
        raise NotFoundError("archived workflow not found", {"workflow_id": workflow_id})
    return success(
        request,
        WorkflowRead.model_validate(
            _workflow_payload(
                {"definition": restored, "status": "draft", "version": restored.version}
            )
        ),
        "workflow restored",
    )


@router.post(
    "/{workflow_id}/execute",
    response_model=ApiEnvelope[dict],
    summary="Execute workflow",
)
async def execute_workflow(
    workflow_id: str,
    payload: ExecuteWorkflowRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_workflow_runtime()
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    if workflow_service.persistence:
        definition = workflow_service.get(workflow_id)
        if definition is None:
            raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
        if definition.project_id != payload.project_id:
            raise PermissionDeniedError(
                detail={
                    "workflow_id": workflow_id,
                    "workflow_project_id": definition.project_id,
                    "project_id": payload.project_id,
                }
            )
        run = await workflow_service.execute(
            definition,
            project_id=payload.project_id,
            input_values=payload.parameters,
            permissions=set(user.get("permissions", [])),
            confirmed=False,
        )
        return success(
            request,
            {
                "run_id": run.id,
                "workflow_id": definition.workflow_id,
                "project_id": run.project_id,
                "status": run.status,
                "progress": run.progress,
                "error": run.error,
            },
            "workflow execution requested",
        )
    workflow = mock_repository.get_workflow(workflow_id)
    if not workflow:
        raise NotFoundError("workflow not found", {"workflow_id": workflow_id})
    task = mock_repository.create_task(
        payload.project_id, "workflow", f"执行工作流：{workflow['name']}"
    )
    return success(request, TaskRead.model_validate(task).model_dump(), "task created")


def _workflow_payload(record: dict) -> dict:
    definition = record["definition"]
    metadata = definition.metadata or {}
    updated_at = record.get("updated_at")
    return {
        "id": definition.workflow_id,
        "name": definition.name,
        "description": definition.description,
        "project_id": definition.project_id,
        "category": metadata.get("category", definition.source_type),
        "node_count": len(definition.nodes),
        "updated_at": updated_at.isoformat() if updated_at else datetime.now(UTC).isoformat(),
        "creator": definition.created_by,
        "owner_id": definition.created_by,
        "visibility": str(metadata.get("visibility", "private")),
        "is_template": bool(metadata.get("is_template", False)),
        "status": record.get("status", "draft"),
        "version": record.get("version", definition.version),
        "nodes": [item.model_dump(mode="json") for item in definition.nodes],
        "edges": [item.model_dump(mode="json") for item in definition.edges],
        "inputs": [item.model_dump(mode="json") for item in definition.inputs],
        "outputs": [item.model_dump(mode="json") for item in definition.outputs],
        "metadata": metadata,
        "source_type": definition.source_type,
        "is_demo": bool(metadata.get("is_demo", False)),
        "seed_version": metadata.get("seed_version"),
    }
