from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.exceptions import PermissionDeniedError
from app.core.response import success
from app.core.security import (
    get_current_user,
    has_global_project_read_access,
    has_project_read_access,
)
from app.repositories.factory import governance_repository

router = APIRouter()


@router.get("", summary="Search project-scoped resources")
async def search_resources(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    project_id: str | None = Query(default=None, max_length=64),
    resource_type: str | None = Query(default=None, alias="type"),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    project_ids = (
        None
        if has_global_project_read_access(user)
        else governance_repository.list_project_ids_for_user(user["id"])
    )
    resolved_project_ids = [project_id] if project_id else project_ids
    normalized_type = resource_type.strip().lower() if resource_type else None
    items: list[dict[str, Any]] = []
    if normalized_type in {None, "project", "项目"}:
        for item in governance_repository.list_projects(q, resolved_project_ids):
            items.append(
                {
                    "id": item["id"],
                    "type": "project",
                    "title": item["name"],
                    "subtitle": item.get("description", ""),
                    "path": f"/project/{item['id']}",
                    "project_id": item["id"],
                }
            )
    if normalized_type in {None, "data", "数据", "layer", "图层"}:
        for item in governance_repository.list_data(
            q, None, None, project_id, None, resolved_project_ids
        ):
            items.append(
                {
                    "id": item["id"],
                    "type": "data",
                    "title": item["name"],
                    "subtitle": f"{item.get('type', '数据')} · {item.get('source', '未知来源')}",
                    "path": "/data",
                    "project_id": item.get("project_id"),
                }
            )
    return success(request, {"items": items[:50], "total": len(items)})
