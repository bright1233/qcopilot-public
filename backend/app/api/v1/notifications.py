from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import success
from app.core.security import get_current_user, has_project_read_access
from app.db.models import Task
from app.mcp.registry import _session_factory

router = APIRouter()


def _visible_task(task: Task, user: dict[str, Any]) -> bool:
    permissions = set(user.get("permissions", []))
    return "*" in permissions or task.user_id in {None, user.get("id")}


@router.get("", summary="List persisted task notifications")
async def list_notifications(
    request: Request,
    project_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    with _session_factory()() as db:
        statement = select(Task).order_by(Task.updated_at.desc()).limit(limit)
        if project_id:
            statement = statement.where(Task.project_id == project_id)
        tasks = [task for task in db.scalars(statement) if _visible_task(task, user)]
    items = [
        {
            "id": task.id,
            "project_id": task.project_id,
            "title": f"{task.task_type} 任务：{task.status}",
            "message": task.error_message or task.metadata_json.get("summary") or task.id,
            "status": task.status,
            "read": bool(task.metadata_json.get("notification_read", False)),
            "created_at": task.updated_at,
            "path": f"/project/{task.project_id}",
        }
        for task in tasks
    ]
    return success(request, {"items": items, "total": len(items)})


@router.patch("/{notification_id}/read", summary="Mark task notification as read")
async def mark_notification_read(
    notification_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    with _session_factory()() as db:
        task = db.get(Task, notification_id)
        if task is None:
            raise NotFoundError("notification not found", {"notification_id": notification_id})
        if not has_project_read_access(user, task.project_id) or not _visible_task(task, user):
            raise PermissionDeniedError(detail={"project_id": task.project_id})
        task.metadata_json = {**(task.metadata_json or {}), "notification_read": True}
        db.commit()
        db.refresh(task)
    return success(request, {"id": task.id, "read": True})
