from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, has_project_read_access
from app.data_query.results import QueryResultStore

router = APIRouter()


def _store() -> QueryResultStore:
    """Build the result store from the current request-process settings."""

    return QueryResultStore(get_settings().stage4_database_url)


@router.get(
    "/{result_id}",
    response_model=ApiEnvelope[dict],
    summary="Get query result summary",
)
async def get_query_result(
    result_id: str,
    request: Request,
    project_id: str = Query(..., min_length=1),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    store = _store()
    record = store.get(result_id, project_id=project_id)
    if record is None:
        raise NotFoundError("query result not found", {"result_id": result_id})
    return success(
        request,
        {
            "result_id": record.id,
            "project_id": record.project_id,
            "query_type": record.query_type,
            "row_count": record.row_count,
            "geometry_type": record.geometry_type,
            "srid": record.srid,
            "bbox": record.bbox_json,
            "status": record.status,
            "created_at": record.created_at,
            "expires_at": record.expires_at,
        },
    )


@router.get(
    "/{result_id}/features",
    response_model=ApiEnvelope[dict],
    summary="Get paginated query result features",
)
async def get_query_result_features(
    result_id: str,
    request: Request,
    project_id: str = Query(..., min_length=1),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    store = _store()
    record = store.get(result_id, project_id=project_id)
    if record is None:
        raise NotFoundError("query result not found", {"result_id": result_id})
    features = store.features(result_id, project_id=project_id, offset=offset, limit=limit)
    return success(
        request,
        {
            "result_id": result_id,
            "offset": offset,
            "limit": limit,
            "total": record.row_count,
            "items": features,
        },
    )
