from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.exceptions import PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, has_project_access
from app.db.models import WorkflowDraft
from app.workflow.persistence import WorkflowVersionConflictError
from app.workflow.schemas import LayerDescriptor, WorkflowDefinition
from app.workflow.service import workflow_service
from app.workflow.worker import WorkerUnavailable

router = APIRouter()
_draft_lock = RLock()
_memory_drafts: dict[str, dict[str, Any]] = {}


class WorkflowDraftCreateRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    workflow: WorkflowDefinition
    draft_id: str | None = Field(default=None, max_length=64)
    planning_audit_id: str | None = Field(default=None, max_length=96)
    conversation_id: str | None = Field(default=None, max_length=64)
    task_id: str | None = Field(default=None, max_length=64)


class WorkflowDraftUpdateRequest(BaseModel):
    workflow: WorkflowDefinition
    expected_revision: int = Field(ge=1)


def _draft_payload(item: dict[str, Any] | WorkflowDraft) -> dict[str, Any]:
    if isinstance(item, WorkflowDraft):
        return {
            "draft_id": item.id,
            "project_id": item.project_id,
            "workflow_id": item.workflow_id,
            "planning_audit_id": item.planning_audit_id,
            "conversation_id": item.conversation_id,
            "task_id": item.task_id,
            "name": item.name,
            "description": item.description,
            "workflow": item.definition_json,
            "revision": item.revision,
            "status": item.status,
            "created_at": item.created_at.isoformat() if item.created_at else None,
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        }
    return item


def _draft_store():
    return workflow_service.persistence.session_factory if workflow_service.persistence else None


def _load_draft(draft_id: str) -> dict[str, Any] | WorkflowDraft | None:
    factory = _draft_store()
    if factory:
        with factory() as session:
            return session.get(WorkflowDraft, draft_id)
    with _draft_lock:
        return _memory_drafts.get(draft_id)


def _assert_draft_access(draft_id: str, user: dict[str, Any]) -> dict[str, Any] | WorkflowDraft:
    draft = _load_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="workflow draft not found")
    project_id = draft.project_id if isinstance(draft, WorkflowDraft) else draft["project_id"]
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    return draft


@router.post(
    "/drafts",
    response_model=ApiEnvelope[dict],
    summary="Create or resume a workflow draft",
)
async def create_workflow_draft(
    payload: WorkflowDraftCreateRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if payload.workflow.project_id != payload.project_id or not has_project_access(
        user, payload.project_id
    ):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    draft_id = payload.draft_id or f"draft_{uuid4().hex[:24]}"
    now = datetime.now(UTC)
    definition = payload.workflow.model_copy(update={"created_by": user["id"]}).model_dump()
    factory = _draft_store()
    if factory:
        with factory() as session:
            existing = session.get(WorkflowDraft, draft_id)
            if existing:
                if existing.project_id != payload.project_id:
                    raise PermissionDeniedError(detail={"project_id": payload.project_id})
                return success(request, _draft_payload(existing), "workflow draft resumed")
            item = WorkflowDraft(
                id=draft_id,
                project_id=payload.project_id,
                workflow_id=payload.workflow.workflow_id,
                planning_audit_id=payload.planning_audit_id,
                conversation_id=payload.conversation_id,
                task_id=payload.task_id,
                name=payload.workflow.name,
                description=payload.workflow.description,
                definition_json=definition,
                revision=1,
                created_by=user["id"],
                created_at=now,
                updated_at=now,
            )
            session.add(item)
            session.commit()
            session.refresh(item)
            return success(request, _draft_payload(item), "workflow draft created")
    item = {
        "draft_id": draft_id,
        "project_id": payload.project_id,
        "workflow_id": payload.workflow.workflow_id,
        "planning_audit_id": payload.planning_audit_id,
        "conversation_id": payload.conversation_id,
        "task_id": payload.task_id,
        "name": payload.workflow.name,
        "description": payload.workflow.description,
        "workflow": definition,
        "revision": 1,
        "status": "editing",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    with _draft_lock:
        _memory_drafts[draft_id] = item
    return success(request, item, "workflow draft created")


@router.get("/drafts/{draft_id}", response_model=ApiEnvelope[dict], summary="Get a workflow draft")
async def get_workflow_draft(
    draft_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    return success(request, _draft_payload(_assert_draft_access(draft_id, user)))


@router.patch(
    "/drafts/{draft_id}",
    response_model=ApiEnvelope[dict],
    summary="Autosave a workflow draft",
)
async def update_workflow_draft(
    draft_id: str,
    payload: WorkflowDraftUpdateRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    draft = _assert_draft_access(draft_id, user)
    now = datetime.now(UTC)
    definition = payload.workflow.model_copy(update={"created_by": user["id"]}).model_dump()
    if isinstance(draft, WorkflowDraft):
        factory = _draft_store()
        with factory() as session:
            item = session.get(WorkflowDraft, draft_id)
            if item is None:
                raise HTTPException(status_code=404, detail="workflow draft not found")
            if item.revision != payload.expected_revision:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "DRAFT_REVISION_CONFLICT",
                        "message": "工作流草稿已被其他窗口更新",
                        "revision": item.revision,
                        "workflow": item.definition_json,
                    },
                )
            item.definition_json = definition
            item.workflow_id = payload.workflow.workflow_id
            item.name = payload.workflow.name
            item.description = payload.workflow.description
            item.revision += 1
            item.updated_at = now
            session.commit()
            session.refresh(item)
            return success(request, _draft_payload(item), "workflow draft autosaved")
    with _draft_lock:
        current = _memory_drafts.get(draft_id)
        if current is None:
            raise HTTPException(status_code=404, detail="workflow draft not found")
        if current["revision"] != payload.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "DRAFT_REVISION_CONFLICT",
                    "message": "工作流草稿已被其他窗口更新",
                    "revision": current["revision"],
                    "workflow": current["workflow"],
                },
            )
        current.update(
            {
                "workflow": definition,
                "workflow_id": payload.workflow.workflow_id,
                "name": payload.workflow.name,
                "description": payload.workflow.description,
                "revision": current["revision"] + 1,
                "updated_at": now.isoformat(),
            }
        )
        return success(request, current, "workflow draft autosaved")


class WorkflowGenerateRequest(BaseModel):
    goal: str = Field(min_length=1)
    project_id: str = Field(min_length=1, max_length=64)
    user_id: str = "system"
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    conversation_id: str | None = Field(default=None, max_length=64)
    preferred_workflow_id: str | None = Field(default=None, max_length=64)


class WorkflowValidateRequest(BaseModel):
    workflow: WorkflowDefinition
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    confirmed: bool = False


class WorkflowExecuteRequest(BaseModel):
    workflow: WorkflowDefinition
    project_id: str = Field(min_length=1, max_length=64)
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    input_values: dict = Field(default_factory=dict)
    confirmed: bool = False
    task_id: str | None = None


@router.post("", response_model=ApiEnvelope[dict], summary="Save a workflow version")
async def save_workflow(
    payload: WorkflowDefinition,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        saved = workflow_service.save(payload.model_copy(update={"created_by": user["id"]}))
    except WorkflowVersionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return success(request, saved.model_dump(), "workflow version saved")


@router.post("/plan", response_model=ApiEnvelope[dict], summary="Plan or reuse a GIS workflow")
@router.post("/generate", response_model=ApiEnvelope[dict], summary="Generate a GIS workflow draft")
async def generate_workflow(
    payload: WorkflowGenerateRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        result = await workflow_service.plan(
            payload.goal,
            project_id=payload.project_id,
            selected_layers=payload.selected_layers,
            user_id=user["id"],
            permissions=set(user.get("permissions", [])),
            conversation_id=payload.conversation_id,
            preferred_workflow_id=payload.preferred_workflow_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return success(
        request,
        {
            "status": result.status,
            "goal": payload.goal,
            "source": result.source,
            "workflow": result.workflow.model_dump() if result.workflow else None,
            "validation": result.validation.model_dump() if result.validation else None,
            "requires_confirmation": bool(result.workflow),
            "repair_attempts": result.repair_attempts,
            "reused_workflow_id": result.selected_workflow_id,
            "reused_workflow_version": result.selected_workflow_version,
            "candidates": [item.model_dump() for item in result.candidates],
            "missing_inputs": result.missing_inputs,
            "questions": result.questions,
            "assumptions": result.assumptions,
            "message": result.message,
            "planning_engine": result.planning_engine,
            "planning_audit_id": result.planning_audit_id,
        },
        "workflow planned",
    )


@router.get(
    "/planning/audits/{project_id}",
    response_model=ApiEnvelope[list[dict]],
    summary="List workflow planning audit records",
)
async def list_workflow_planning_audits(
    project_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if workflow_service.persistence is None:
        return success(request, [], "workflow planning audit is memory-only")
    return success(
        request,
        workflow_service.persistence.list_planning_audits(project_id, limit=50),
        "workflow planning audits listed",
    )


@router.post("/validate", response_model=ApiEnvelope[dict], summary="Validate a GIS workflow")
async def validate_workflow(
    payload: WorkflowValidateRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.workflow.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.workflow.project_id})
    result = workflow_service.validate(
        payload.workflow,
        layers=payload.selected_layers,
        permissions=set(user.get("permissions", [])),
        confirmed=payload.confirmed,
    )
    return success(request, result.model_dump(), "workflow validated")


@router.post(
    "/execute", response_model=ApiEnvelope[dict], summary="Execute a confirmed GIS workflow"
)
async def execute_workflow(
    payload: WorkflowExecuteRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    if payload.workflow.project_id != payload.project_id:
        raise PermissionDeniedError(
            detail={
                "workflow_project_id": payload.workflow.project_id,
                "project_id": payload.project_id,
            }
        )
    try:
        run = await workflow_service.execute(
            payload.workflow,
            project_id=payload.project_id,
            layers=payload.selected_layers,
            input_values=payload.input_values,
            permissions=set(user.get("permissions", [])),
            confirmed=payload.confirmed,
            task_id=payload.task_id,
        )
    except WorkerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return success(request, _run_payload(run), "workflow execution accepted")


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
    }
