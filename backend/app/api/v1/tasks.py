from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import (
    get_current_user,
    has_global_project_read_access,
    has_project_read_access,
)
from app.repositories.factory import runtime_repository
from app.schemas.models import TaskConfirmRequest, TaskListData, TaskRead
from app.services.copilot import stream_resume_copilot, stream_retry_copilot

router = APIRouter()


def _require_task_access(task: dict[str, Any] | None, user: dict[str, Any]) -> dict[str, Any]:
    if not task:
        raise NotFoundError("task not found")
    project_id = task.get("project_id")
    if not project_id or not has_project_read_access(user, str(project_id)):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if not has_global_project_read_access(user) and task.get("user_id") != user.get("id"):
        raise PermissionDeniedError(detail={"task_id": task.get("id")})
    return task


@router.get("", response_model=ApiEnvelope[TaskListData], summary="List tasks")
async def list_tasks(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    user_scope = None if "*" in set(user.get("permissions", [])) else str(user["id"])
    items = runtime_repository.list_tasks(user_id=user_scope)
    start = (page - 1) * page_size
    values = [TaskRead.model_validate(item) for item in items[start : start + page_size]]
    return success(
        request, TaskListData(items=values, total=len(items), page=page, page_size=page_size)
    )


@router.get("/{task_id}", response_model=ApiEnvelope[TaskRead], summary="Get task detail")
async def get_task(
    task_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    task = _require_task_access(runtime_repository.get_task(task_id), user)
    return success(request, TaskRead.model_validate(task))


@router.post("/{task_id}/cancel", response_model=ApiEnvelope[TaskRead], summary="Cancel task")
async def cancel_task(
    task_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    from app.agent.orchestrator import copilot_orchestrator

    _require_task_access(runtime_repository.get_task(task_id), user)
    task = copilot_orchestrator.cancel(task_id, runtime_repository)
    if not task:
        raise NotFoundError("task not found", {"task_id": task_id})
    return success(request, TaskRead.model_validate(task), "task cancelled")


@router.post("/{task_id}/confirm", summary="Confirm and resume an agent task")
async def confirm_task(
    task_id: str,
    payload: TaskConfirmRequest,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    approved = payload.approved
    if approved is None:
        approved = payload.decision == "approve"
    return StreamingResponse(
        stream_resume_copilot(
            task_id,
            approved,
            runtime_repository,
            confirmation_id=payload.confirmation_id,
            comment=payload.comment,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{task_id}/retry", summary="Retry a failed agent task")
async def retry_task(
    task_id: str,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    return StreamingResponse(
        stream_retry_copilot(task_id, runtime_repository),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{task_id}/events", summary="Get persisted task events")
async def list_task_events(
    task_id: str,
    request: Request,
    after_sequence: int = Query(0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    return success(
        request,
        {"task_id": task_id, "items": runtime_repository.list_events(task_id, after_sequence)},
    )


@router.get("/{task_id}/steps", summary="Get persisted task steps")
async def list_task_steps(
    task_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    items = getattr(runtime_repository, "list_steps", lambda _task_id: [])(task_id)
    return success(request, {"task_id": task_id, "items": items})


@router.get("/{task_id}/tool-calls", summary="Get persisted tool calls")
async def list_task_tool_calls(
    task_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    items = getattr(runtime_repository, "list_tool_calls", lambda _task_id: [])(task_id)
    return success(request, {"task_id": task_id, "items": items})


@router.get("/{task_id}/confirmations", summary="Get persisted confirmations")
async def list_task_confirmations(
    task_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _require_task_access(runtime_repository.get_task(task_id), user)
    items = getattr(runtime_repository, "list_confirmations", lambda _task_id: [])(task_id)
    return success(request, {"task_id": task_id, "items": items})
