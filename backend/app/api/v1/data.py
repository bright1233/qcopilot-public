import csv
import io
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import (
    get_current_user,
    has_global_project_read_access,
    has_project_access,
    has_project_read_access,
)
from app.repositories.factory import governance_repository
from app.schemas.models import (
    DataAssetCreate,
    DataAssetRead,
    DataAssetUpdate,
    DataListData,
    DataPreviewRead,
    DataSummaryRead,
)
from app.services.data_asset_storage import DataAssetStorageError, data_asset_storage

router = APIRouter()


def _asset_for_user(asset_id: str, user: dict[str, Any]) -> dict[str, Any]:
    asset = governance_repository.get_data(asset_id)
    if not asset:
        raise NotFoundError("data asset not found", {"asset_id": asset_id})
    if asset.get("project_id") and not has_project_read_access(user, asset["project_id"]):
        raise PermissionDeniedError(detail={"project_id": asset["project_id"]})
    return asset


def _asset_for_write(asset_id: str, user: dict[str, Any]) -> dict[str, Any]:
    asset = _asset_for_user(asset_id, user)
    if asset.get("project_id") and not has_project_access(user, asset["project_id"]):
        raise PermissionDeniedError(detail={"project_id": asset["project_id"]})
    return asset


def _size_label(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    value = float(size_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{size_bytes} B"


@router.get("", response_model=ApiEnvelope[DataListData], summary="List data assets")
async def list_data(
    request: Request,
    keyword: str | None = None,
    type: str | None = None,
    source: str | None = None,
    project_id: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    project_ids = (
        None
        if has_global_project_read_access(user)
        else governance_repository.list_project_ids_for_user(user["id"])
    )
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    if project_ids is None:
        items = governance_repository.list_data(keyword, type, source, project_id, status)
    else:
        items = governance_repository.list_data(
            keyword, type, source, project_id, status, project_ids=project_ids
        )
    start = (page - 1) * page_size
    page_items = [DataAssetRead.model_validate(item) for item in items[start : start + page_size]]
    return success(
        request, DataListData(items=page_items, total=len(items), page=page, page_size=page_size)
    )


@router.get("/summary", response_model=ApiEnvelope[DataSummaryRead], summary="Get data summary")
async def get_data_summary(
    request: Request,
    project_id: str | None = Query(default=None, min_length=1, max_length=64),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if project_id and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    project_ids = (
        None
        if has_global_project_read_access(user)
        else governance_repository.list_project_ids_for_user(user["id"])
    )
    summary_project_ids = [project_id] if project_id else project_ids
    summary = governance_repository.data_summary(summary_project_ids)
    return success(request, DataSummaryRead.model_validate(summary))


@router.get("/{asset_id}", response_model=ApiEnvelope[DataAssetRead], summary="Get data asset")
async def get_data_asset(
    asset_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    asset = _asset_for_user(asset_id, user)
    return success(request, DataAssetRead.model_validate(asset))


@router.post(
    "/{asset_id}/upload",
    response_model=ApiEnvelope[DataAssetRead],
    summary="Upload bytes for a data asset",
)
async def upload_data_asset(
    asset_id: str,
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    settings = get_settings()
    _asset_for_write(asset_id, user)
    content = await file.read(settings.data_asset_max_file_size_bytes + 1)
    try:
        metadata = data_asset_storage.put_bytes(
            content,
            asset_id=asset_id,
            filename=file.filename or "upload.bin",
            content_type=file.content_type,
        )
    except DataAssetStorageError as exc:
        raise AppError(str(exc), code=41300, status_code=413) from exc
    metadata["size"] = _size_label(len(content))
    metadata["preview_available"] = Path(metadata["filename"]).suffix.lower() in {
        ".csv",
        ".tsv",
        ".json",
        ".geojson",
        ".txt",
        ".md",
    }
    updated = governance_repository.update_data(
        asset_id,
        {"file_metadata": metadata, "source": "文件上传", "status": "uploaded"},
    )
    if not updated:
        data_asset_storage.delete(asset_id)
        raise NotFoundError("data asset not found", {"asset_id": asset_id})
    return success(request, DataAssetRead.model_validate(updated), message="data asset uploaded")


@router.get(
    "/{asset_id}/preview",
    response_model=ApiEnvelope[DataPreviewRead],
    summary="Preview an uploaded data asset",
)
async def preview_data_asset(
    asset_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    asset = _asset_for_user(asset_id, user)
    metadata = asset
    filename = metadata.get("filename")
    try:
        path = data_asset_storage.path_for_asset(asset_id, filename)
    except FileNotFoundError:
        return success(
            request,
            DataPreviewRead(
                available=False,
                kind="unavailable",
                filename=filename,
                content_type=metadata.get("content_type"),
                size_bytes=int(metadata.get("size_bytes") or 0),
                checksum=metadata.get("checksum"),
                message="服务端未找到该数据资产文件，请重新上传。",
            ),
        )
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    base = {
        "available": True,
        "filename": filename or path.name,
        "content_type": metadata.get("content_type"),
        "size_bytes": len(raw),
        "checksum": metadata.get("checksum"),
        "download_url": f"/api/v1/data/{asset_id}/download",
    }
    if suffix in {".csv", ".tsv"}:
        dialect = "excel-tab" if suffix == ".tsv" else "excel"
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace")), dialect))
        return success(
            request,
            DataPreviewRead(
                **base,
                kind="table",
                columns=rows[0][:100] if rows else [],
                rows=[row[:100] for row in rows[1:21]],
            ),
        )
    if suffix in {".json", ".geojson"}:
        try:
            document = json.loads(raw.decode("utf-8-sig"))
            if suffix == ".geojson" and isinstance(document, dict):
                features = document.get("features", [])
                properties = [item.get("properties", {}) for item in features[:20]]
                columns = sorted({key for item in properties for key in item})
                return success(
                    request,
                    DataPreviewRead(
                        **base,
                        kind="geojson",
                        columns=columns[:100],
                        rows=[
                            [str(item.get(column, "")) for column in columns[:100]]
                            for item in properties
                        ],
                    ),
                )
            return success(
                request,
                DataPreviewRead(
                    **base,
                    kind="json",
                    text=json.dumps(document, ensure_ascii=False)[:8000],
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            return success(
                request,
                DataPreviewRead(
                    **{**base, "available": False},
                    kind="binary",
                    message="JSON 文件无法解析。",
                ),
            )
    if suffix in {".txt", ".md", ".log"} or str(
        metadata.get("content_type", "")
    ).startswith("text/"):
        return success(
            request,
            DataPreviewRead(
                **base,
                kind="text",
                text=raw.decode("utf-8-sig", errors="replace")[:8000],
            ),
        )
    return success(
        request,
        DataPreviewRead(
            **{**base, "available": False},
            kind="binary",
            message="该文件已真实保存，但当前类型暂不提供在线预览。",
        ),
    )


@router.get("/{asset_id}/download", summary="Download an uploaded data asset")
async def download_data_asset(
    asset_id: str,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    asset = _asset_for_user(asset_id, user)
    try:
        path = data_asset_storage.path_for_asset(asset_id, asset.get("filename"))
    except FileNotFoundError as exc:
        raise NotFoundError("uploaded data asset file not found", {"asset_id": asset_id}) from exc
    return FileResponse(
        path,
        filename=asset.get("filename") or path.name,
        media_type=asset.get("content_type") or "application/octet-stream",
    )


@router.post("", response_model=ApiEnvelope[DataAssetRead], summary="Create data asset")
async def create_data_asset(
    payload: DataAssetCreate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    asset = governance_repository.create_data(payload.model_dump())
    return success(request, DataAssetRead.model_validate(asset), message="data asset created")


@router.patch("/{asset_id}", response_model=ApiEnvelope[DataAssetRead], summary="Update data asset")
async def update_data_asset(
    asset_id: str,
    payload: DataAssetUpdate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _asset_for_write(asset_id, user)
    if payload.project_id and not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    asset = governance_repository.update_data(asset_id, payload.model_dump(exclude_unset=True))
    if not asset:
        raise NotFoundError("data asset not found", {"asset_id": asset_id})
    return success(request, DataAssetRead.model_validate(asset), message="data asset updated")


@router.delete("/{asset_id}", summary="Delete data asset")
async def delete_data_asset(
    asset_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _asset_for_write(asset_id, user)
    if not governance_repository.delete_data(asset_id):
        raise NotFoundError("data asset not found", {"asset_id": asset_id})
    return success(request, {"id": asset_id, "deleted": True}, message="data asset deleted")
