from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.exceptions import PermissionDeniedError
from app.core.response import success
from app.core.security import get_current_user, has_project_read_access
from app.services.storage_summary import StorageSummaryService

router = APIRouter()


@router.get("/summary", summary="Get measured storage usage and configured capacity")
async def get_storage_summary(
    request: Request,
    project_id: str | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    return success(request, StorageSummaryService().summary(project_id))
