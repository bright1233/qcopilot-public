from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.core.exceptions import PermissionDeniedError
from app.core.response import success
from app.core.security import get_current_user, has_project_read_access
from app.data_query.region_catalog import spatial_region_catalog

router = APIRouter()


@router.get("/search", summary="Search governed spatial regions")
async def search_spatial_regions(
    request: Request,
    query: str = Query(min_length=1, max_length=128),
    project_id: str | None = Query(default=None, max_length=64),
    region_type: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_current_user),  # noqa: B008
):
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    items = [
        item.as_dict()
        for item in spatial_region_catalog.search(
            query,
            project_id=project_id,
            region_type=region_type,
            limit=limit,
        )
    ]
    return success(request, {"items": items, "total": len(items)})
