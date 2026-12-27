import json
import math
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, has_project_access, has_project_read_access
from app.db.session import build_engine
from app.repositories.factory import governance_repository
from app.schemas.models import LayerRead, LayerTreeRead, LayerUpdate

router = APIRouter()


_FEATURE_SELECTS: dict[str, str] = {
    "hongya_hazard_points": """
        id, hazard_type, county, township, longitude, latitude,
        threatened_people, threatened_households, threatened_property_wan,
        danger_level, scale_level, trigger_factor, threat_object,
        discovered_at, aspect_deg, volume, source_update_time,
        ST_AsGeoJSON(geom) AS geom
    """,
    "hongya_earthquakes": """
        id, event_time, longitude, latitude, depth_km, magnitude_type,
        magnitude, epicenter, event_type, ST_AsGeoJSON(geom) AS geom
    """,
    "hongya_osm_roads": """
        id, name, highway, osm_id, tags, ST_AsGeoJSON(geom) AS geom
    """,
    "hongya_osm_waterways": """
        id, name, waterway, osm_id, tags, ST_AsGeoJSON(geom) AS geom
    """,
    "hongya_admin_boundary_members": """
        id, role, osm_ref, tags, ST_AsGeoJSON(geom) AS geom
    """,
    "zhaoyuan_gold_deposits": """
        id, dep_id, site_name, dev_stat, code_list, grade,
        longitude, latitude, ST_AsGeoJSON(geom) AS geom
    """,
    "zhaoyuan_osm_roads": """
        id, name, highway, osm_id, tags, ST_AsGeoJSON(geom) AS geom
    """,
    "zhaoyuan_osm_waterways": """
        id, name, waterway, osm_id, tags, ST_AsGeoJSON(geom) AS geom
    """,
    "zhaoyuan_admin_boundary": """
        id, name, osm_ref, tags, ST_AsGeoJSON(geom) AS geom
    """,
    # Assam site-selection layers are imported from the public GeoPackage into
    # the governed PostGIS schema.  Properties remain JSONB so the source
    # file's heterogeneous OSM attributes survive the import unchanged.
    "assam_roads": """
        id, properties, ST_AsGeoJSON(geom) AS geom
    """,
    "assam_protected_regions": """
        id, properties, ST_AsGeoJSON(geom) AS geom
    """,
    "assam_water_polygons": """
        id, properties, ST_AsGeoJSON(geom) AS geom
    """,
    "assam_water_polylines": """
        id, properties, ST_AsGeoJSON(geom) AS geom
    """,
    "assam_boundary": """
        id, properties, ST_AsGeoJSON(geom) AS geom
    """,
}


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


@router.get(
    "/{project_id}/layers",
    response_model=ApiEnvelope[LayerTreeRead],
    summary="Get project layer tree",
)
async def get_project_layers(
    project_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    layers = LayerTreeRead.model_validate(governance_repository.get_layers(project_id))
    return success(request, layers)


@router.patch(
    "/{project_id}/layers/{layer_id}",
    response_model=ApiEnvelope[LayerRead],
    summary="Update project layer display state",
)
async def update_project_layer(
    project_id: str,
    layer_id: str,
    payload: LayerUpdate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    layer = governance_repository.update_layer(
        project_id, layer_id, payload.model_dump(exclude_unset=True)
    )
    if layer is None:
        raise PermissionDeniedError(detail={"layer_id": layer_id, "project_id": project_id})
    return success(request, LayerRead.model_validate(layer), message="layer display state updated")


@router.get(
    "/{project_id}/layers/{layer_id}/features",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Get project layer features",
)
async def get_project_layer_features(
    project_id: str,
    layer_id: str,
    request: Request,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    bbox: str | None = Query(default=None, max_length=160),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    settings = get_settings()
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    layer = governance_repository.get_layer(project_id, layer_id)
    if layer is None:
        raise NotFoundError("layer not found", {"layer_id": layer_id, "project_id": project_id})
    if layer["type"] == "raster" or not layer.get("feature_table"):
        if layer["type"] != "raster" and layer.get("artifact_id"):
            return success(
                request,
                _read_workflow_artifact_features(
                    project_id=project_id,
                    layer=layer,
                    offset=offset,
                    limit=limit,
                    bbox=bbox,
                ),
            )
        raise AppError(
            "该图层不支持矢量要素查询，请使用栅格预览或瓦片接口。",
            code=42201,
            status_code=422,
            detail={
                "layer_id": layer_id,
                "layer_type": layer["type"],
                "feature_endpoint": layer.get("feature_endpoint"),
            },
        )
    binding = governance_repository.get_layer_data_binding(project_id, layer_id)
    if binding is None:
        raise AppError(
            "该图层暂无可用的服务端要素数据绑定。",
            code=42202,
            status_code=422,
            detail={"layer_id": layer_id, "project_id": project_id},
        )
    select_list = _FEATURE_SELECTS[binding["table"]]
    table_name = binding["table"]
    schema_name = settings.stage4_schema_name
    bbox_values: list[float] | None = None
    if bbox:
        try:
            bbox_values = [float(value.strip()) for value in bbox.split(",")]
        except ValueError as exc:
            raise AppError(
                "bbox 参数格式无效，应为 minX,minY,maxX,maxY。", code=42203, status_code=422
            ) from exc
        if len(bbox_values) != 4 or not all(math.isfinite(value) for value in bbox_values):
            raise AppError(
                "bbox 参数格式无效，应为 minX,minY,maxX,maxY。", code=42203, status_code=422
            )
        if bbox_values[0] >= bbox_values[2] or bbox_values[1] >= bbox_values[3]:
            raise AppError("bbox 范围无效，最小坐标必须小于最大坐标。", code=42203, status_code=422)
    spatial_clause = ""
    bbox_params: dict[str, float] = {}
    if bbox_values:
        spatial_clause = (
            " AND ST_Intersects(geom, ST_MakeEnvelope(:minx, :miny, :maxx, :maxy, 4326))"
        )
        bbox_params = {
            "minx": bbox_values[0],
            "miny": bbox_values[1],
            "maxx": bbox_values[2],
            "maxy": bbox_values[3],
        }
    with build_engine(settings.stage4_database_url).connect() as connection:
        total = int(
            connection.execute(
                text(
                    f'SELECT count(*) FROM "{schema_name}"."{table_name}" '
                    f"WHERE project_id = :project_id{spatial_clause}"
                ),
                {"project_id": project_id, **bbox_params},
            ).scalar_one()
        )
        rows = connection.execute(
            text(
                f'SELECT {select_list} FROM "{schema_name}"."{table_name}" '
                f"WHERE project_id = :project_id{spatial_clause} "
                "ORDER BY id LIMIT :limit OFFSET :offset"
            ),
            {"project_id": project_id, "limit": limit, "offset": offset, **bbox_params},
        ).mappings()
        items = []
        for row in rows:
            item = {str(key): _json_safe(value) for key, value in row.items()}
            if isinstance(item.get("geom"), str):
                item["geom"] = json.loads(item["geom"])
            items.append(item)
    return success(
        request,
        {
            "project_id": project_id,
            "layer_id": layer_id,
            "offset": offset,
            "limit": limit,
            "bbox": bbox_values,
            "total": total,
            "items": items,
        },
    )


@router.get(
    "/{project_id}/layers/{layer_id}/raster",
    response_class=FileResponse,
    summary="Download a project-scoped raster layer",
)
async def get_project_layer_raster(
    project_id: str,
    layer_id: str,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    """Serve a governed workflow raster to the OpenLayers GeoTIFF loader."""

    settings = get_settings()
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    layer = governance_repository.get_layer(project_id, layer_id)
    if layer is None:
        raise NotFoundError("layer not found", {"layer_id": layer_id, "project_id": project_id})
    if layer["type"] != "raster" or not layer.get("artifact_id"):
        raise AppError("该图层不是工作流栅格结果。", code=42206, status_code=422)
    from app.workflow.service import workflow_service

    if workflow_service.persistence is None:
        raise AppError("工作流持久化未启用。", code=50302, status_code=503)
    durable = workflow_service.persistence.get_artifact(
        str(layer["artifact_id"]), project_id=project_id
    )
    if durable is None or durable.get("artifact_type") != "raster":
        raise AppError("工作流栅格制品不可用。", code=42207, status_code=422)
    root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
    if root is None:
        raise AppError("工作流结果存储未配置。", code=50301, status_code=503)
    from app.workflow.artifacts import ArtifactStore

    try:
        path = ArtifactStore(root).path_for_external(str(layer["artifact_id"]))
    except FileNotFoundError as exc:
        raise AppError("工作流栅格文件已过期或不存在。", code=41005, status_code=410) from exc
    return FileResponse(path, media_type="image/tiff", filename=f"{layer_id}.tif")


def _read_workflow_artifact_features(
    *, project_id: str, layer: dict[str, Any], offset: int, limit: int, bbox: str | None
) -> dict[str, Any]:
    """Read a persisted workflow GeoJSON artifact through the governed layer.

    The artifact is project-scoped by the layer row and checked again against
    ``workflow_artifacts`` before reading.  Coordinates are normalized to
    WGS84 so the existing OpenLayers feature contract remains unchanged.
    """

    settings = get_settings()
    from app.workflow.service import workflow_service

    artifact_id = str(layer["artifact_id"])
    if workflow_service.persistence is None:
        raise AppError("工作流持久化未启用。", code=50302, status_code=503)
    durable = workflow_service.persistence.get_artifact(artifact_id, project_id=project_id)
    if durable is None or durable.get("artifact_type") != "vector":
        raise AppError("工作流结果制品不可用。", code=42204, status_code=422)
    root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
    if root is None:
        raise AppError("工作流结果存储未配置。", code=50301, status_code=503)
    from app.workflow.artifacts import ArtifactStore

    try:
        path = ArtifactStore(root).path_for_external(artifact_id)
    except FileNotFoundError as exc:
        raise AppError("工作流结果文件已过期或不存在。", code=41004, status_code=410) from exc
    try:
        import geopandas as gpd

        frame = gpd.read_file(path)
        if frame.crs is not None:
            frame = frame.to_crs("EPSG:4326")
        if bbox:
            values = [float(item.strip()) for item in bbox.split(",")]
            if len(values) != 4 or values[0] >= values[2] or values[1] >= values[3]:
                raise ValueError("invalid bbox")
            from shapely.geometry import box

            frame = frame[frame.geometry.intersects(box(*values))]
        total = int(len(frame))
        payload = json.loads(frame.iloc[offset : offset + limit].to_json())
    except ValueError as exc:
        raise AppError(
            "bbox 参数格式无效，应为 minX,minY,maxX,maxY。", code=42203, status_code=422
        ) from exc
    except Exception as exc:
        raise AppError("工作流结果要素读取失败。", code=42205, status_code=422) from exc
    items: list[dict[str, Any]] = []
    for feature in payload.get("features", []):
        items.append({**feature.get("properties", {}), "geom": feature.get("geometry")})
    return {
        "project_id": project_id,
        "layer_id": layer["id"],
        "offset": offset,
        "limit": limit,
        "bbox": bbox,
        "total": total,
        "items": items,
    }
