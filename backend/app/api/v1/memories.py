from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import has_project_access, has_project_read_access, require_permission
from app.memory.service import memory_repository
from app.memory.vector import MemoryVectorService
from app.schemas.models import (
    MemoryCandidateDecision,
    MemoryCandidateListData,
    MemoryCandidateRead,
    MemoryCreate,
    MemoryListData,
    MemoryRead,
    MemoryRecallData,
    MemoryRecallRequest,
    MemorySnapshot,
    MemoryUpdate,
)

router = APIRouter()
sessions_router = APIRouter()


def _current_user(request: Request) -> dict:
    return getattr(request.state, "current_user", {})


def _ensure_project_access(request: Request, project_id: str, *, writable: bool = False) -> dict:
    user = _current_user(request)
    allowed = (
        has_project_access(user, project_id)
        if writable
        else has_project_read_access(user, project_id)
    )
    if not allowed:
        raise PermissionDeniedError(detail={"project_id": project_id})
    return user


def _read_permission(request: Request) -> dict:
    user = _current_user(request)
    return require_permission(user, "memory.read")


def _write_permission(request: Request) -> dict:
    user = _current_user(request)
    return require_permission(user, "memory.write")


def _share_permission(request: Request) -> dict:
    user = _current_user(request)
    permissions = set(user.get("permissions", []))
    if (
        "*" not in permissions
        and "memory.share" not in permissions
        and "memory.review" not in permissions
    ):
        raise PermissionDeniedError(detail={"permission": "memory.share"})
    return user


def _review_permission(request: Request) -> dict:
    user = _current_user(request)
    permissions = set(user.get("permissions", []))
    if "*" not in permissions and "memory.review" not in permissions:
        raise PermissionDeniedError(detail={"permission": "memory.review"})
    return user


@router.get("", response_model=ApiEnvelope[MemoryListData], summary="List project memories")
async def list_memories(
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
    memory_type: Literal["working", "session", "long_term"] | None = None,
    status: Literal["active", "corrected", "deleted"] | None = None,
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=20, ge=1, le=100),
):
    _read_permission(request)
    user = _ensure_project_access(request, project_id)
    items, total = memory_repository.list_records(
        project_id=project_id,
        user_id=str(user["id"]),
        memory_type=memory_type,
        status=status,
        page=page,
        page_size=page_size,
    )
    data = MemoryListData(
        items=[MemoryRead.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return success(request, data)


@router.post("", response_model=ApiEnvelope[MemoryRead], summary="Create project memory")
async def create_memory(payload: MemoryCreate, request: Request):
    _write_permission(request)
    if payload.scope_type == "project" or payload.visibility == "project":
        _share_permission(request)
    user = _ensure_project_access(request, payload.project_id, writable=True)
    item = memory_repository.create(
        project_id=payload.project_id,
        session_id=payload.session_id,
        user_id=str(user["id"]),
        memory_type=payload.memory_type,
        category=payload.category,
        content=payload.content,
        source_refs=payload.source_refs,
        confidence=payload.confidence,
        scope_type=payload.scope_type,
        visibility=payload.visibility,
        memory_key=payload.memory_key,
        source_type=payload.source_type,
        source_id=payload.source_id,
        source_version=payload.source_version,
        confidence_reason=payload.confidence_reason,
        sensitivity=payload.sensitivity,
        expires_at=payload.expires_at,
        supersedes_id=payload.supersedes_id,
        metadata=payload.metadata,
    )
    return success(request, MemoryRead.model_validate(item), message="memory created")


@router.post(
    "/recall",
    response_model=ApiEnvelope[MemoryRecallData],
    summary="Recall project memories",
)
async def recall_memories(payload: MemoryRecallRequest, request: Request):
    _read_permission(request)
    user = _ensure_project_access(request, payload.project_id)
    items, total = memory_repository.recall(
        project_id=payload.project_id,
        user_id=str(user["id"]),
        conversation_id=payload.conversation_id,
        query=payload.query,
        memory_type=payload.memory_type,
        category=payload.category,
        limit=payload.limit,
    )
    if get_settings().memory_vector_enabled:
        vector_items, _ = await MemoryVectorService(
            memory_repository, settings=get_settings()
        ).recall(
            project_id=payload.project_id,
            user_id=str(user["id"]),
            conversation_id=payload.conversation_id,
            query=payload.query,
            memory_type=payload.memory_type,
            category=payload.category,
            limit=payload.limit,
        )
        merged = {item["id"]: item for item in items}
        for item in reversed(vector_items):
            merged[item["id"]] = item
        items = list(merged.values())[: payload.limit]
        total = len(items)
    data = MemoryRecallData(
        items=[MemoryRead.model_validate(item) for item in items],
        total=total,
        query=payload.query,
    )
    return success(request, data)


@router.patch(
    "/{memory_id}",
    response_model=ApiEnvelope[MemoryRead],
    summary="Correct project memory",
)
async def update_memory(memory_id: str, payload: MemoryUpdate, request: Request):
    _write_permission(request)
    user = _current_user(request)
    changes = payload.model_dump(exclude_unset=True)
    existing = memory_repository.get(memory_id, user_id=str(user["id"]))
    if not existing:
        raise NotFoundError("memory not found", {"memory_id": memory_id})
    _ensure_project_access(request, existing["project_id"], writable=True)
    if (
        existing.get("scope_type") == "project"
        or existing.get("visibility") == "project"
        or changes.get("scope_type") == "project"
        or changes.get("visibility") == "project"
    ):
        _share_permission(request)
    item = memory_repository.update(
        memory_id,
        project_id=existing["project_id"],
        user_id=str(user["id"]),
        changes=changes,
    )
    if not item:
        raise NotFoundError("memory not found", {"memory_id": memory_id})
    return success(request, MemoryRead.model_validate(item), message="memory updated")


@router.delete(
    "/{memory_id}",
    response_model=ApiEnvelope[MemoryRead],
    summary="Delete project memory",
)
async def delete_memory(memory_id: str, request: Request):
    _write_permission(request)
    user = _current_user(request)
    existing = memory_repository.get(memory_id, user_id=str(user["id"]))
    if not existing:
        raise NotFoundError("memory not found", {"memory_id": memory_id})
    _ensure_project_access(request, existing["project_id"], writable=True)
    if existing.get("scope_type") == "project" or existing.get("visibility") == "project":
        _share_permission(request)
    item = memory_repository.delete(
        memory_id,
        project_id=existing["project_id"],
        user_id=str(user["id"]),
    )
    if not item:
        raise NotFoundError("memory not found", {"memory_id": memory_id})
    return success(request, MemoryRead.model_validate(item), message="memory deleted")


@sessions_router.get(
    "/{session_id}/memory-snapshot",
    response_model=ApiEnvelope[MemorySnapshot],
    summary="Build a session memory snapshot",
)
async def get_memory_snapshot(
    session_id: str,
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
):
    _read_permission(request)
    user = _ensure_project_access(request, project_id)
    snapshot = memory_repository.snapshot(
        project_id=project_id,
        session_id=session_id,
        user_id=str(user["id"]),
    )
    return success(request, MemorySnapshot.model_validate(snapshot))


@router.get(
    "/candidates",
    response_model=ApiEnvelope[MemoryCandidateListData],
    summary="List pending memory candidates",
)
async def list_memory_candidates(
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
    status: Literal["pending", "approved", "rejected", "blocked"] | None = None,
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=20, ge=1, le=100),
):
    _review_permission(request)
    user = _ensure_project_access(request, project_id, writable=False)
    items, total = memory_repository.list_candidates(
        project_id=project_id,
        user_id=str(user["id"]),
        status=status,
        page=page,
        page_size=page_size,
    )
    data = MemoryCandidateListData(
        items=[MemoryCandidateRead.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return success(request, data)


@router.post(
    "/candidates/{candidate_id}/approve",
    response_model=ApiEnvelope[MemoryRead],
    summary="Approve a memory candidate",
)
async def approve_memory_candidate(
    candidate_id: str,
    payload: MemoryCandidateDecision,
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
):
    user = _review_permission(request)
    candidate = memory_repository.get_candidate(
        candidate_id,
        project_id=project_id,
        user_id=str(user["id"]),
    )
    if candidate is None:
        # Candidate approval uses a project query parameter so the service can
        # enforce the same tenant boundary as ordinary memory mutations.
        raise NotFoundError("memory candidate not found", {"candidate_id": candidate_id})
    project_id = candidate["project_id"]
    _ensure_project_access(request, project_id, writable=True)
    item = memory_repository.approve_candidate(
        candidate_id,
        reviewer_id=str(user["id"]),
        project_id=project_id,
        scope_type=payload.scope_type,
        visibility=payload.visibility,
    )
    if item is None:
        raise NotFoundError("memory candidate not found", {"candidate_id": candidate_id})
    return success(request, MemoryRead.model_validate(item), message="memory candidate approved")


@router.post(
    "/candidates/{candidate_id}/reject",
    response_model=ApiEnvelope[MemoryCandidateRead],
    summary="Reject a memory candidate",
)
async def reject_memory_candidate(
    candidate_id: str,
    payload: MemoryCandidateDecision,
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
):
    user = _review_permission(request)
    _ensure_project_access(request, project_id, writable=True)
    item = memory_repository.reject_candidate(
        candidate_id,
        project_id=project_id,
        reviewer_id=str(user["id"]),
        reason=payload.comment or "rejected_by_user",
    )
    if item is None:
        raise NotFoundError("memory candidate not found", {"candidate_id": candidate_id})
    return success(
        request,
        MemoryCandidateRead.model_validate(item),
        message="memory candidate rejected",
    )
