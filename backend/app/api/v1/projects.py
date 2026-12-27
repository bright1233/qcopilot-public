from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import (
    get_current_user,
    has_global_project_read_access,
    has_project_access,
    has_project_read_access,
)
from app.repositories.factory import governance_repository, runtime_repository
from app.schemas.models import (
    ProjectArchiveRead,
    ProjectCreate,
    ProjectListData,
    ProjectMemberRead,
    ProjectMembersData,
    ProjectMemberUpsert,
    ProjectRead,
    ProjectUpdate,
)

router = APIRouter()


@router.get("/{project_id}/conversations", summary="List project conversations")
async def list_project_conversations(
    project_id: str,
    request: Request,
    keyword: str | None = Query(default=None, max_length=100),
    include_archived: bool = Query(default=False),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    # Only administrators or a dedicated audit permission can inspect all
    # project conversations. Public project visibility does not grant history
    # visibility.
    permissions = set(user.get("permissions", []))
    user_scope = None if {"*", "conversation.history.manage"} & permissions else str(user["id"])
    items = runtime_repository.list_conversations(
        project_id,
        user_id=user_scope,
        include_archived=include_archived,
        keyword=keyword,
    )
    return success(request, {"items": items, "total": len(items)})


@router.get(
    "/{project_id}/members",
    response_model=ApiEnvelope[ProjectMembersData],
    summary="List project members",
)
async def list_project_members(
    project_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    items = [
        ProjectMemberRead.model_validate(item)
        for item in governance_repository.list_project_members(project_id)
    ]
    return success(
        request,
        ProjectMembersData(items=items, total=len(items), page=1, page_size=max(len(items), 1)),
    )


@router.put(
    "/{project_id}/members/{user_id}",
    response_model=ApiEnvelope[ProjectMemberRead],
    summary="Add or update project member",
)
async def upsert_project_member(
    project_id: str,
    user_id: str,
    payload: ProjectMemberUpsert,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if payload.user_id != user_id:
        raise PermissionDeniedError(detail={"user_id": user_id})
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    member = governance_repository.upsert_project_member(project_id, user_id, payload.role)
    if not member:
        raise NotFoundError(
            "project or user not found", {"project_id": project_id, "user_id": user_id}
        )
    return success(
        request, ProjectMemberRead.model_validate(member), message="project member saved"
    )


@router.delete(
    "/{project_id}/members/{user_id}",
    summary="Remove project member",
)
async def remove_project_member(
    project_id: str,
    user_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if not governance_repository.remove_project_member(project_id, user_id):
        raise NotFoundError(
            "project member not found", {"project_id": project_id, "user_id": user_id}
        )
    return success(request, {"project_id": project_id, "user_id": user_id, "deleted": True})


@router.get("", response_model=ApiEnvelope[ProjectListData], summary="List projects")
async def list_projects(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = None,
    type: str | None = Query(default=None, min_length=1, max_length=64),
    status: str | None = Query(default=None, min_length=1, max_length=32),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    project_ids = (
        None
        if has_global_project_read_access(user)
        else governance_repository.list_project_ids_for_user(user["id"])
    )
    items = (
        governance_repository.list_projects(
            keyword, project_ids, project_type=type, status=status
        )
        if project_ids is None
        else governance_repository.list_projects(
            keyword, project_ids, project_type=type, status=status
        )
    )
    start = (page - 1) * page_size
    page_items = [ProjectRead.model_validate(item) for item in items[start : start + page_size]]
    return success(
        request, ProjectListData(items=page_items, total=len(items), page=page, page_size=page_size)
    )


@router.get("/{project_id}", response_model=ApiEnvelope[ProjectRead], summary="Get project detail")
async def get_project(
    project_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    project = governance_repository.get_project(project_id)
    if not project:
        raise NotFoundError("project not found", {"project_id": project_id})
    return success(request, ProjectRead.model_validate(project))


@router.post("", response_model=ApiEnvelope[ProjectRead], summary="Create project")
async def create_project(
    payload: ProjectCreate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    project = governance_repository.create_project(payload.model_dump(), owner_user_id=user["id"])
    return success(request, ProjectRead.model_validate(project), message="project created")


@router.patch("/{project_id}", response_model=ApiEnvelope[ProjectRead], summary="Update project")
async def update_project(
    project_id: str,
    payload: ProjectUpdate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    project = governance_repository.update_project(
        project_id, payload.model_dump(exclude_unset=True)
    )
    if not project:
        raise NotFoundError("project not found", {"project_id": project_id})
    return success(request, ProjectRead.model_validate(project), message="project updated")


@router.post(
    "/{project_id}/archive",
    response_model=ApiEnvelope[ProjectArchiveRead],
    summary="Archive project",
)
async def archive_project(
    project_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    project = governance_repository.archive_project(project_id)
    if not project:
        raise NotFoundError("project not found", {"project_id": project_id})
    return success(request, ProjectArchiveRead.model_validate(project), message="project archived")
