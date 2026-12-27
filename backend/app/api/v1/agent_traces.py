from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.core.exceptions import PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import has_project_read_access, require_permission
from app.repositories.factory import runtime_repository
from app.schemas.models import AgentTraceListData, AgentTraceRead

router = APIRouter()


@router.get("", response_model=ApiEnvelope[AgentTraceListData], summary="List Agent Gateway traces")
async def list_agent_traces(
    request: Request,
    project_id: str = Query(min_length=1, max_length=64),
    task_id: str | None = Query(default=None, min_length=1, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    user = getattr(request.state, "current_user", {})
    require_permission(user, "agent.trace.read")
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    items = getattr(runtime_repository, "list_agent_traces", lambda **_: [])(
        project_id=project_id, task_id=task_id, page=page, page_size=page_size
    )
    values = [AgentTraceRead.model_validate(item) for item in items]
    total = getattr(runtime_repository, "count_agent_traces", lambda **_: len(values))(
        project_id=project_id, task_id=task_id
    )
    summary = getattr(runtime_repository, "summarize_agent_traces", lambda **_: {})(
        project_id=project_id, task_id=task_id
    )
    return success(
        request,
        AgentTraceListData(
            items=values,
            total=total,
            page=page,
            page_size=page_size,
            completed=summary.get("completed", 0),
            failed=summary.get("failed", 0),
            retries=summary.get("retries", 0),
        ),
    )
