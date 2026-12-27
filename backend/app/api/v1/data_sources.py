from datetime import UTC, datetime
from time import perf_counter

from fastapi import APIRouter, Query, Request
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import has_project_read_access, require_permission
from app.data_query.catalog import DataSourceCatalog, schema_registry
from app.data_query.schemas import (
    DataSourceConnectionTestRead,
    DataSourceCreate,
    DataSourceRead,
    DataSourceUpdate,
    SchemaRefreshRequest,
    SchemaRefreshResult,
    SchemaRegistryRead,
)
from app.repositories.factory import governance_repository

router = APIRouter()


def _visible(request: Request, source: dict, project_id: str | None = None) -> bool:
    user = getattr(request.state, "current_user", None)
    if not user or "*" in set(user.get("permissions", [])):
        return True
    scopes = set(source.get("project_scope", []))
    if project_id and scopes and project_id not in scopes:
        return False
    return not scopes or any(has_project_read_access(user, project_id) for project_id in scopes)


def _require_source_admin(request: Request) -> None:
    user = getattr(request.state, "current_user", None)
    if user:
        require_permission(user, "data.sources.manage")


@router.get(
    "",
    response_model=ApiEnvelope[list[DataSourceRead]],
    summary="List registered data sources",
)
async def list_data_sources(
    request: Request,
    project_id: str | None = Query(default=None, min_length=1, max_length=64),
):
    user = getattr(request.state, "current_user", None)
    if project_id and user and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    items = [
        DataSourceRead.model_validate(item)
        for item in governance_repository.list_data_sources()
        if _visible(request, item, project_id)
    ]
    return success(request, items)


@router.post(
    "",
    response_model=ApiEnvelope[DataSourceRead],
    summary="Register data source",
)
async def create_data_source(payload: DataSourceCreate, request: Request):
    _require_source_admin(request)
    source = governance_repository.create_data_source(payload.model_dump())
    return success(request, DataSourceRead.model_validate(source), message="data source created")


@router.patch(
    "/{data_source_id}",
    response_model=ApiEnvelope[DataSourceRead],
    summary="Update data source",
)
async def update_data_source(data_source_id: str, payload: DataSourceUpdate, request: Request):
    _require_source_admin(request)
    source = governance_repository.update_data_source(
        data_source_id, payload.model_dump(exclude_unset=True)
    )
    if not source:
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    return success(request, DataSourceRead.model_validate(source), message="data source updated")


@router.delete("/{data_source_id}", summary="Delete data source")
async def delete_data_source(data_source_id: str, request: Request):
    _require_source_admin(request)
    source = governance_repository.get_data_source(data_source_id)
    if source is None or not _visible(request, source):
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    if not governance_repository.delete_data_source(data_source_id):
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    return success(request, {"id": data_source_id, "deleted": True}, message="data source deleted")


@router.get(
    "/{data_source_id}/schema",
    response_model=ApiEnvelope[SchemaRegistryRead],
    summary="Get registered data source schema",
)
async def get_data_source_schema(data_source_id: str, request: Request):
    source = governance_repository.get_data_source(data_source_id)
    if source is None or not _visible(request, source):
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    registry = SchemaRegistryRead.model_validate(schema_registry.grouped(data_source_id))
    return success(request, registry)


@router.post(
    "/{data_source_id}/schema/refresh",
    response_model=ApiEnvelope[SchemaRefreshResult],
    summary="Refresh data source schema registry",
)
async def refresh_data_source_schema(
    data_source_id: str,
    payload: SchemaRefreshRequest,
    request: Request,
):
    _require_source_admin(request)
    source = governance_repository.get_data_source(data_source_id)
    if source is None or not _visible(request, source):
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    try:
        result = schema_registry.refresh(
            data_source_id,
            mode=payload.mode,
            schema_name=payload.schema_name,
        )
    except KeyError as exc:
        raise NotFoundError("data source not found", {"data_source_id": data_source_id}) from exc
    except ValueError as exc:
        raise AppError("data source schema refresh failed", detail={"reason": str(exc)}) from exc
    return success(request, SchemaRefreshResult.model_validate(result))


@router.post(
    "/{data_source_id}/connection-test",
    response_model=ApiEnvelope[DataSourceConnectionTestRead],
    summary="Test a registered data source connection",
)
async def test_data_source_connection(data_source_id: str, request: Request):
    """Run a bounded server-side ``SELECT 1`` without returning credentials."""

    settings = get_settings()
    source = governance_repository.get_data_source(data_source_id)
    if source is None or not _visible(request, source):
        raise NotFoundError("data source not found", {"data_source_id": data_source_id})
    checked_at = datetime.now(UTC)
    if source.get("status") != "active":
        result = DataSourceConnectionTestRead(
            data_source_id=data_source_id,
            status="disabled",
            checked_at=checked_at,
            message="数据源已停用，未执行连接测试",
        )
        return success(request, result, "data source is disabled")

    started = perf_counter()
    engine = None
    try:
        connection_url = DataSourceCatalog().connection_url(data_source_id)
        engine = create_engine(
            connection_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": settings.database_connect_timeout}
            if connection_url.startswith("postgresql")
            else {},
        )
        with engine.connect() as connection:
            connection.execute(text("select 1"))
        result = DataSourceConnectionTestRead(
            data_source_id=data_source_id,
            status="healthy",
            checked_at=checked_at,
            latency_ms=round((perf_counter() - started) * 1000, 2),
            message="数据源连接正常",
        )
    except Exception as exc:  # noqa: BLE001 - health endpoint must return a safe status
        result = DataSourceConnectionTestRead(
            data_source_id=data_source_id,
            status="unavailable",
            checked_at=checked_at,
            latency_ms=round((perf_counter() - started) * 1000, 2),
            error_code=type(exc).__name__,
            message="数据源连接不可用，请检查服务端凭据引用和依赖服务",
        )
    finally:
        if engine is not None:
            engine.dispose()
    return success(request, result, "data source connection tested")
