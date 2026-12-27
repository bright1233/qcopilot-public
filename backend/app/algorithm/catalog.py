from __future__ import annotations

import builtins
import copy
import hashlib
import importlib.util
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import Algorithm, AlgorithmAuditEvent, AlgorithmVersion
from app.workflow.contracts import validate_parameter_schema
from app.workflow.registry import GISToolRegistry, gis_tool_registry
from app.workflow.schemas import GISToolDefinition


class AlgorithmNotFoundError(KeyError):
    pass


class AlgorithmConflictError(ValueError):
    pass


class AlgorithmValidationError(ValueError):
    def __init__(self, message: str, result: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.result = result or {"valid": False, "errors": [message], "warnings": []}


def _now() -> datetime:
    return datetime.now(UTC)


def _fingerprint(definition: dict[str, Any]) -> str:
    payload = json.dumps(
        {
            "input_ports": definition.get("input_ports", []),
            "output_ports": definition.get("output_ports", []),
            "parameter_schema": definition.get("parameter_schema", {}),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _runtime_status(definition: dict[str, Any]) -> dict[str, Any]:
    handler = str(definition.get("handler", ""))
    backend = str(definition.get("execution_backend", ""))
    if not handler:
        return {"status": "unavailable", "reason": "missing_handler", "capabilities": []}
    capabilities: list[dict[str, Any]] = []
    if handler.startswith("vector_tools") or backend == "geopandas":
        capabilities.append(
            {"name": "geopandas", "available": importlib.util.find_spec("geopandas") is not None}
        )
    if handler.startswith("raster_tools") or backend == "rasterio":
        capabilities.append(
            {"name": "rasterio", "available": importlib.util.find_spec("rasterio") is not None}
        )
    available = all(item["available"] for item in capabilities) if capabilities else True
    return {
        "status": "ready" if available else "unavailable",
        "reason": None if available else "runtime_dependency_missing",
        "capabilities": capabilities,
    }


def _definition_payload(definition: GISToolDefinition) -> dict[str, Any]:
    payload = definition.model_dump(mode="json")
    domain, subcategory = _CATALOG_PATHS.get(
        definition.name, (definition.catalog_domain, definition.catalog_subcategory)
    )
    payload["catalog_domain"] = domain
    payload["catalog_subcategory"] = subcategory
    return payload


_SCENARIO_TAGS: dict[str, list[str]] = {
    "vector.buffer": ["通用空间分析", "找矿预测", "地质灾害风险评估"],
    "vector.clip": ["通用空间分析", "区域调查"],
    "vector.intersection": ["通用空间分析", "找矿预测", "区域调查"],
    "vector.union": ["通用空间分析", "区域调查"],
    "vector.dissolve": ["通用空间分析", "地层建模"],
    "vector.centroids": ["通用空间分析", "空间分析"],
    "vector.convex_hull": ["通用空间分析", "空间分析"],
    "vector.polygon_to_line": ["通用空间分析", "空间分析", "数据转换"],
    "vector.points_along_lines": ["通用空间分析", "空间分析", "采样分析"],
    "vector.minimum_bounding_geometry": ["通用空间分析", "空间分析"],
    "vector.voronoi": ["通用空间分析", "空间分析", "邻域分析"],
    "vector.mean_center": ["通用空间分析", "空间分析", "空间统计"],
    "vector.central_feature": ["通用空间分析", "空间分析", "空间统计"],
    "vector.standard_deviation_ellipse": ["通用空间分析", "空间分析", "空间统计"],
    "vector.nearest_neighbor_index": ["通用空间分析", "空间分析", "空间统计"],
    "vector.moran_i": ["通用空间分析", "空间分析", "空间统计", "空间自相关"],
    "vector.hotspot_gi_star": ["通用空间分析", "空间分析", "空间统计", "热点分析"],
    "vector.local_moran_i": ["通用空间分析", "空间分析", "空间统计", "空间自相关", "LISA"],
    "vector.weighted_site_score": ["通用空间分析", "空间分析", "设施选址", "综合评价"],
    "raster.cost_distance": ["通用空间分析", "空间分析", "栅格分析", "设施选址", "路径分析"],
    "raster.least_cost_path": ["通用空间分析", "空间分析", "栅格分析", "路径分析", "设施选址"],
    "raster.kernel_density": ["通用空间分析", "空间分析", "栅格分析", "密度分析", "热点分析"],
    "raster.kriging_interpolation": ["通用空间分析", "空间分析", "插值分析", "地球化学数据处理"],
    "vector.network_shortest_path": ["通用空间分析", "空间分析", "网络分析", "应急响应"],
    "vector.network_service_area": ["通用空间分析", "空间分析", "网络分析", "设施选址"],
    "vector.simplify": ["通用空间分析", "空间分析"],
    "vector.merge": ["通用空间分析", "区域调查"],
    "vector.triangulate": ["通用空间分析", "空间分析"],
    "vector.select_by_attribute": ["通用空间分析", "地球化学异常提取"],
    "vector.select_by_location": ["通用空间分析", "找矿预测"],
    "raster.reproject": ["通用空间分析", "基础底图"],
    "raster.resample": ["通用空间分析", "基础底图"],
    "raster.clip": ["通用空间分析", "区域调查"],
    "raster.slope": ["通用空间分析", "地形分析", "地质灾害风险评估"],
    "raster.aspect": ["通用空间分析", "地形分析"],
    "raster.hillshade": ["通用空间分析", "地形分析", "地质信息提取"],
    "raster.normalize": ["通用空间分析", "栅格分析", "空间分析"],
    "raster.focal_statistics": ["通用空间分析", "栅格分析", "空间分析"],
    "raster.fill_nodata": ["通用空间分析", "栅格分析", "数据预处理"],
    "raster.mosaic": ["通用空间分析", "栅格分析", "数据预处理"],
    "raster.stack_bands": ["通用空间分析", "栅格分析", "数据预处理"],
    "raster.curvature": ["通用空间分析", "地形分析"],
    "raster.tpi": ["通用空间分析", "地形分析"],
    "raster.tri": ["通用空间分析", "地形分析"],
    "raster.roughness": ["通用空间分析", "地形分析"],
    "raster.zonal_statistics": ["通用空间分析", "地球化学数据处理", "空间分析"],
    "raster.weighted_overlay": ["通用空间分析", "预测区类别划分", "空间分析"],
    "raster.rasterize_vector": ["通用空间分析", "空间分析", "栅格分析"],
    "raster.proximity": ["通用空间分析", "空间分析", "栅格分析", "找矿预测"],
    "raster.idw_interpolation": ["通用空间分析", "空间分析", "插值分析", "地球化学数据处理"],
    "raster.nearest_interpolation": ["通用空间分析", "空间分析", "插值分析"],
    "raster.tin_interpolation": ["通用空间分析", "空间分析", "插值分析"],
    "raster.rbf_interpolation": ["通用空间分析", "空间分析", "插值分析", "地球化学数据处理"],
    "raster.fill_sinks": ["通用空间分析", "空间分析", "水文分析", "地质灾害风险评估"],
    "raster.flow_direction_d8": ["通用空间分析", "空间分析", "水文分析", "地质灾害风险评估"],
    "raster.flow_accumulation": ["通用空间分析", "空间分析", "水文分析", "地质灾害风险评估"],
    "raster.polygonize": ["通用空间分析", "空间分析", "栅格分析", "数据导出"],
    "raster.raster_calculator": ["通用空间分析", "找矿预测"],
}

# Stable presentation taxonomy. Scenario tags remain free-form planning
# metadata and are intentionally kept separate from this two-level UI tree.
_CATALOG_PATHS: dict[str, tuple[str, str]] = {
    "vector.buffer": ("空间分析", "矢量分析"),
    "vector.clip": ("空间分析", "矢量分析"),
    "vector.intersection": ("空间分析", "矢量分析"),
    "vector.union": ("空间分析", "矢量分析"),
    "vector.dissolve": ("空间分析", "矢量分析"),
    "vector.reproject": ("空间分析", "数据导出"),
    "vector.select_by_attribute": ("地球化学数据处理", "异常筛选"),
    "vector.select_by_location": ("空间分析", "矢量分析"),
    "vector.spatial_join": ("空间分析", "矢量分析"),
    "vector.nearest": ("空间分析", "矢量分析"),
    "vector.fix_geometries": ("空间分析", "矢量分析"),
    "vector.multipart_to_singlepart": ("空间分析", "矢量分析"),
    "vector.centroids": ("空间分析", "矢量分析"),
    "vector.convex_hull": ("空间分析", "矢量分析"),
    "vector.polygon_to_line": ("空间分析", "矢量分析"),
    "vector.points_along_lines": ("空间分析", "矢量分析"),
    "vector.minimum_bounding_geometry": ("空间分析", "矢量分析"),
    "vector.voronoi": ("空间分析", "矢量分析"),
    "vector.mean_center": ("空间分析", "空间统计"),
    "vector.central_feature": ("空间分析", "空间统计"),
    "vector.standard_deviation_ellipse": ("空间分析", "空间统计"),
    "vector.nearest_neighbor_index": ("空间分析", "空间统计"),
    "vector.moran_i": ("空间分析", "空间统计"),
    "vector.hotspot_gi_star": ("空间分析", "空间统计"),
    "vector.local_moran_i": ("空间分析", "空间统计"),
    "vector.weighted_site_score": ("空间分析", "综合评价"),
    "vector.network_shortest_path": ("空间分析", "网络分析"),
    "vector.network_service_area": ("空间分析", "网络分析"),
    "vector.simplify": ("空间分析", "矢量分析"),
    "vector.merge": ("空间分析", "矢量分析"),
    "vector.triangulate": ("空间分析", "矢量分析"),
    "vector.calculate_field": ("空间分析", "多元统计"),
    "vector.statistics": ("空间分析", "多元统计"),
    "raster.clip": ("空间分析", "栅格分析"),
    "raster.reproject": ("空间分析", "数据导出"),
    "raster.resample": ("空间分析", "栅格分析"),
    "raster.calculate": ("空间分析", "栅格分析"),
    "raster.slope": ("地质信息提取", "地形分析"),
    "raster.aspect": ("地质信息提取", "地形分析"),
    "raster.hillshade": ("地质信息提取", "地形分析"),
    "raster.normalize": ("空间分析", "栅格分析"),
    "raster.focal_statistics": ("空间分析", "栅格分析"),
    "raster.fill_nodata": ("空间分析", "栅格分析"),
    "raster.mosaic": ("空间分析", "栅格分析"),
    "raster.stack_bands": ("空间分析", "栅格分析"),
    "raster.curvature": ("空间分析", "地形分析"),
    "raster.tpi": ("空间分析", "地形分析"),
    "raster.tri": ("空间分析", "地形分析"),
    "raster.roughness": ("空间分析", "地形分析"),
    "raster.zonal_statistics": ("空间分析", "多元统计"),
    "raster.weighted_overlay": ("预测区类别划分", "综合评价"),
    "raster.rasterize_vector": ("空间分析", "栅格分析"),
    "raster.proximity": ("空间分析", "栅格分析"),
    "raster.cost_distance": ("空间分析", "成本距离"),
    "raster.least_cost_path": ("空间分析", "路径分析"),
    "raster.kernel_density": ("空间分析", "密度分析"),
    "raster.kriging_interpolation": ("空间分析", "插值分析"),
    "raster.idw_interpolation": ("空间分析", "插值分析"),
    "raster.nearest_interpolation": ("空间分析", "插值分析"),
    "raster.tin_interpolation": ("空间分析", "插值分析"),
    "raster.rbf_interpolation": ("空间分析", "插值分析"),
    "raster.fill_sinks": ("空间分析", "水文分析"),
    "raster.flow_direction_d8": ("空间分析", "水文分析"),
    "raster.flow_accumulation": ("空间分析", "水文分析"),
    "raster.polygonize": ("空间分析", "数据导出"),
    "raster.statistics": ("空间分析", "多元统计"),
    "raster.reclassify": ("空间分析", "栅格分析"),
    "raster.mask": ("空间分析", "栅格分析"),
}


def _record_from_definition(
    definition: GISToolDefinition,
    *,
    status: str = "published",
    owner_id: str = "system",
    source_type: str = "builtin",
    created_by: str = "system",
) -> dict[str, Any]:
    payload = _definition_payload(definition)
    payload["scenario_tags"] = list(
        payload.get("scenario_tags") or _SCENARIO_TAGS.get(definition.name, [])
    )
    runtime = _runtime_status(payload)
    return {
        "id": definition.name,
        "name": definition.name,
        "label": definition.label,
        "description": definition.description,
        "category": definition.category,
        "scenario_tags": payload["scenario_tags"],
        "source_type": source_type,
        "owner_id": owner_id,
        "visibility": "public",
        "current_version": definition.version,
        "status": status,
        "version": definition.version,
        "definition": payload,
        "handler": definition.handler,
        "schema_fingerprint": _fingerprint(payload),
        "validation_status": "passed",
        "validation_result": {"valid": True, "errors": [], "warnings": []},
        "runtime_requirements": {
            "execution_backend": definition.execution_backend,
            "provider": definition.provider,
            "source_algorithm_id": definition.source_algorithm_id,
            "execution_queue": definition.execution_queue,
            "resource_class": definition.resource_class,
            "runtime_status": runtime,
        },
        "published": status == "published",
        "enabled": bool(definition.enabled and status == "published"),
        "created_by": created_by,
        "created_at": None,
        "updated_at": None,
        "published_at": None,
    }


class AlgorithmCatalog:
    """Algorithm catalog shared by the management API and node library.

    Development uses a process-local catalog so the application can run
    without PostgreSQL. Production uses the Alembic-backed catalog; built-in
    GIS definitions are imported lazily on first access as a safe migration
    bridge for existing deployments.
    """

    _memory_records: dict[tuple[str, str], dict[str, Any]] = {}
    _memory_audit: list[dict[str, Any]] = []

    def __init__(
        self, registry: GISToolRegistry | None = None, *, settings: Settings | None = None
    ) -> None:
        self.registry = registry or gis_tool_registry
        self.settings = settings or get_settings()
        self._postgres = self.settings.repository.lower() == "postgres"
        self._session_factory: sessionmaker[Session] | None = None

    def _ensure_memory_seeded(self) -> None:
        if self._memory_records:
            return
        for definition in self.registry.list(enabled_only=False):
            record = _record_from_definition(definition)
            self._memory_records[(record["id"], record["version"])] = record

    def _factory(self) -> sessionmaker[Session]:
        if self._session_factory is None:
            engine = create_engine(
                self.settings.database_url,
                pool_pre_ping=True,
                connect_args={"connect_timeout": self.settings.database_connect_timeout}
                if self.settings.database_url.startswith("postgresql")
                else {},
            )
            self._session_factory = sessionmaker(
                bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
            )
        return self._session_factory

    def _ensure_postgres_seeded(self, session: Session) -> None:
        now = _now()
        changed = False
        for definition in self.registry.list(enabled_only=False):
            existing_algorithm = session.get(Algorithm, definition.name)
            desired_tags = list(_SCENARIO_TAGS.get(definition.name, definition.scenario_tags))
            if existing_algorithm is not None:
                if not existing_algorithm.scenario_tags and desired_tags:
                    existing_algorithm.scenario_tags = desired_tags
                    changed = True
                existing_version = session.get(
                    AlgorithmVersion, f"{definition.name}@{definition.version}"
                )
                if existing_version is not None:
                    payload = dict(existing_version.definition_json or {})
                    desired_path = _CATALOG_PATHS.get(
                        definition.name,
                        (definition.catalog_domain, definition.catalog_subcategory),
                    )
                    path_changed = (
                        payload.get("catalog_domain") != desired_path[0]
                        or payload.get("catalog_subcategory") != desired_path[1]
                    )
                    if path_changed:
                        payload.update(
                            {
                                "catalog_domain": desired_path[0],
                                "catalog_subcategory": desired_path[1],
                            }
                        )
                        existing_version.definition_json = payload
                        changed = True
                    if desired_tags and payload.get("scenario_tags") != desired_tags:
                        existing_version.definition_json = {
                            **payload,
                            "scenario_tags": desired_tags,
                        }
                        changed = True
                    continue
            changed = True
            payload = _definition_payload(definition)
            algorithm = Algorithm(
                id=definition.name,
                label=definition.label,
                description=definition.description,
                category=definition.category,
                scenario_tags=list(
                    payload.get("scenario_tags") or _SCENARIO_TAGS.get(definition.name, [])
                ),
                source_type="builtin",
                owner_id="system",
                visibility="public",
                current_version=definition.version,
                status="published",
                created_at=now,
                updated_at=now,
            )
            version = AlgorithmVersion(
                id=f"{definition.name}@{definition.version}",
                algorithm_id=definition.name,
                version=definition.version,
                definition_json=payload,
                handler=definition.handler,
                schema_fingerprint=_fingerprint(payload),
                validation_status="passed",
                validation_result_json={"valid": True, "errors": [], "warnings": []},
                runtime_requirements_json={
                    "execution_backend": definition.execution_backend,
                    "provider": definition.provider,
                    "source_algorithm_id": definition.source_algorithm_id,
                    "execution_queue": definition.execution_queue,
                    "resource_class": definition.resource_class,
                    "runtime_status": _runtime_status(payload),
                },
                published=True,
                enabled=definition.enabled,
                created_by="system",
                created_at=now,
                published_at=now,
            )
            if existing_algorithm is None:
                session.add(algorithm)
            session.add(version)
        if changed:
            session.commit()

    def _postgres_list(
        self,
        *,
        query: str = "",
        category: str | None = None,
        status: str | None = None,
        actor_id: str | None = None,
        permissions: set[str] | None = None,
        public_only: bool = False,
    ) -> list[dict[str, Any]]:
        with self._factory()() as session:
            self._ensure_postgres_seeded(session)
            stmt = select(Algorithm, AlgorithmVersion).join(
                AlgorithmVersion, AlgorithmVersion.algorithm_id == Algorithm.id
            )
            if category:
                stmt = stmt.where(Algorithm.category == category)
            if public_only:
                stmt = stmt.where(Algorithm.visibility == "public")
            rows = session.execute(stmt).all()
            values = [self._row_payload(algorithm, version) for algorithm, version in rows]
        if status:
            values = [item for item in values if item["status"] == status]
        values = self._visible(values, actor_id=actor_id, permissions=permissions)
        return self._filter(values, query)

    @staticmethod
    def _row_payload(algorithm: Algorithm, version: AlgorithmVersion) -> dict[str, Any]:
        definition = dict(version.definition_json or {})
        return {
            "id": algorithm.id,
            "name": algorithm.id,
            "label": algorithm.label,
            "description": algorithm.description,
            "category": algorithm.category,
            "scenario_tags": list(algorithm.scenario_tags or definition.get("scenario_tags", [])),
            "source_type": algorithm.source_type,
            "owner_id": algorithm.owner_id,
            "visibility": algorithm.visibility,
            "current_version": algorithm.current_version,
            "status": "published"
            if version.published and version.enabled
            else "disabled"
            if version.published
            else "draft",
            "version": version.version,
            "definition": definition,
            "handler": version.handler,
            "schema_fingerprint": version.schema_fingerprint,
            "validation_status": version.validation_status,
            "validation_result": version.validation_result_json or {},
            "runtime_requirements": version.runtime_requirements_json or {},
            "published": version.published,
            "enabled": version.enabled,
            "created_by": version.created_by,
            "created_at": algorithm.created_at.isoformat() if algorithm.created_at else None,
            "updated_at": algorithm.updated_at.isoformat() if algorithm.updated_at else None,
            "published_at": version.published_at.isoformat() if version.published_at else None,
        }

    @staticmethod
    def _filter(values: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
        needle = query.strip().lower()
        if not needle:
            return sorted(
                values, key=lambda item: (str(item.get("category")), str(item.get("label")))
            )
        return sorted(
            [
                item
                for item in values
                if needle
                in " ".join(
                    str(item.get(key, ""))
                    for key in ("id", "label", "description", "category", "handler")
                ).lower()
            ],
            key=lambda item: str(item.get("label", "")),
        )

    @staticmethod
    def _visible(
        values: list[dict[str, Any]],
        *,
        actor_id: str | None = None,
        permissions: set[str] | None = None,
        public_only: bool = False,
    ) -> list[dict[str, Any]]:
        if public_only:
            return [item for item in values if item.get("visibility") == "public"]
        if actor_id is None and not permissions:
            return values
        permissions = permissions or set()
        if "*" in permissions or "algorithm.manage" in permissions:
            return values
        return [
            item
            for item in values
            if item.get("visibility") == "public" or item.get("owner_id") == actor_id
        ]

    def list(
        self,
        *,
        query: str = "",
        category: str | None = None,
        status: str | None = None,
        actor_id: str | None = None,
        permissions: set[str] | None = None,
        public_only: bool = False,
    ) -> list[dict[str, Any]]:
        if self._postgres:
            try:
                return self._postgres_list(
                    query=query,
                    category=category,
                    status=status,
                    actor_id=actor_id,
                    permissions=permissions,
                    public_only=public_only,
                )
            except SQLAlchemyError:
                if self.settings.is_production_runtime:
                    raise
        self._ensure_memory_seeded()
        values = list(self._memory_records.values())
        if category:
            values = [item for item in values if item["category"] == category]
        if status:
            values = [item for item in values if item["status"] == status]
        values = self._visible(
            values, actor_id=actor_id, permissions=permissions, public_only=public_only
        )
        return self._filter(copy.deepcopy(values), query)

    def sync_registry(self, registry: GISToolRegistry) -> None:
        """Apply catalog release gates to an in-process executor registry."""
        for item in self.list():
            try:
                definition = registry.get(item["id"], item["version"])
                definition.enabled = bool(item["enabled"] and item["published"])
                definition.scenario_tags = list(
                    item.get("scenario_tags") or definition.scenario_tags
                )
            except KeyError:
                # Load reviewed aliases into a fresh worker registry. The
                # handler itself is still constrained by the trusted adapter
                # list during registration.
                payload = dict(item.get("definition") or {})
                try:
                    accepted = {
                        "name",
                        "version",
                        "label",
                        "description",
                        "category",
                        "input_ports",
                        "output_ports",
                        "parameter_schema",
                        "supported_geometry_types",
                        "supported_crs_modes",
                        "execution_backend",
                        "risk_level",
                        "side_effect_level",
                        "idempotent",
                        "estimated_cost_class",
                        "resource_class",
                        "required_permissions",
                        "handler",
                        "tags",
                        "runtime_tool_name",
                        "scenario_tags",
                        "catalog_domain",
                        "catalog_subcategory",
                        "provider",
                        "source_algorithm_id",
                        "provider_version",
                        "license",
                        "documentation_url",
                        "execution_queue",
                        "aliases",
                    }
                    runtime_payload = {
                        key: value for key, value in payload.items() if key in accepted
                    }
                    runtime_payload.setdefault(
                        "execution_backend",
                        "rasterio" if str(payload.get("category")) == "raster" else "geopandas",
                    )
                    runtime_payload.setdefault(
                        "resource_class",
                        "memory_heavy" if str(payload.get("category")) == "raster" else "cpu_light",
                    )
                    registry.register(
                        GISToolDefinition.model_validate(
                            runtime_payload
                            | {"enabled": bool(item["enabled"] and item["published"])}
                        )
                    )
                except (ValueError, KeyError):
                    continue

    def get(
        self,
        algorithm_id: str,
        version: str | None = None,
        *,
        actor_id: str | None = None,
        permissions: set[str] | None = None,
        public_only: bool = False,
    ) -> dict[str, Any]:
        values = self.list(actor_id=actor_id, permissions=permissions, public_only=public_only)
        matches = [item for item in values if item["id"] == algorithm_id]
        if version:
            matches = [item for item in matches if item["version"] == version]
        if not matches:
            raise AlgorithmNotFoundError(algorithm_id)
        return copy.deepcopy(sorted(matches, key=lambda item: item["version"])[-1])

    def audit(self, algorithm_id: str | None = None) -> builtins.list[dict[str, Any]]:
        if self._postgres:
            try:
                with self._factory()() as session:
                    stmt = select(AlgorithmAuditEvent).order_by(
                        AlgorithmAuditEvent.created_at.desc()
                    )
                    if algorithm_id:
                        stmt = stmt.where(AlgorithmAuditEvent.algorithm_id == algorithm_id)
                    return [
                        {
                            "id": item.id,
                            "algorithm_id": item.algorithm_id,
                            "version": item.version,
                            "action": item.action,
                            "actor_id": item.actor_id,
                            "detail": item.detail_json or {},
                            "created_at": item.created_at.isoformat(),
                        }
                        for item in session.scalars(stmt).all()
                    ]
            except SQLAlchemyError:
                if self.settings.is_production_runtime:
                    raise
        values = self._memory_audit
        return copy.deepcopy(
            [item for item in values if not algorithm_id or item["algorithm_id"] == algorithm_id]
        )

    def validate(self, definition: dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        required = ("name", "label", "description", "category", "version", "handler")
        for field in required:
            if not str(definition.get(field, "")).strip():
                errors.append(f"缺少必填字段：{field}")
        handler = str(definition.get("handler", ""))
        definitions = self.registry.list(enabled_only=False)
        trusted_handlers = {item.handler for item in definitions}
        if handler and handler not in trusted_handlers:
            errors.append("处理器未部署或未列入受信任处理器清单")
        runtime_tool_name = self._resolve_runtime_tool_name(definition)
        runtime_definition = next(
            (item for item in definitions if item.name == runtime_tool_name), None
        )
        if runtime_definition is None:
            errors.append("新增算法必须绑定已部署的 runtime_tool_name")
        elif handler and handler != runtime_definition.handler:
            errors.append("handler 必须与 runtime_tool_name 对应的受信任处理器一致")
        if definition.get("version") and not str(definition["version"]).startswith("v"):
            errors.append("版本号必须使用 v 主版本格式，例如 v1")
        schema = definition.get("parameter_schema", {})
        if schema and not isinstance(schema, dict):
            errors.append("参数 Schema 必须是 JSON 对象")
        elif isinstance(schema, dict):
            errors.extend(validate_parameter_schema(schema))
        if not definition.get("input_ports"):
            warnings.append("未定义输入端口，算法只能处理固定上下文")
        result = {"valid": not errors, "errors": errors, "warnings": warnings}
        if errors:
            raise AlgorithmValidationError("算法契约校验失败", result)
        return result

    def _resolve_runtime_tool_name(self, definition: dict[str, Any]) -> str:
        explicit = str(definition.get("runtime_tool_name") or "").strip()
        if explicit:
            return explicit
        name = str(definition.get("name") or "").strip()
        names = {item.name for item in self.registry.list(enabled_only=False)}
        if name in names:
            return name
        handler = str(definition.get("handler") or "")
        candidates = [
            item.name for item in self.registry.list(enabled_only=False) if item.handler == handler
        ]
        # A deployed handler is the executable semantic boundary. Legacy
        # clients may omit the alias; choose the canonical (sorted) runtime
        # tool when several catalog aliases point at the same handler.
        return candidates[0] if candidates else ""

    def _ensure_runtime_definition(self, payload: dict[str, Any]) -> None:
        """Make a reviewed alias visible to the local compiler registry.

        The first implementation supports aliases to deployed built-in
        adapters. New executable code still has to be shipped and added to
        the trusted handler list before it can be registered.
        """
        name = str(payload["name"])
        version = str(payload["version"])
        try:
            self.registry.get(name, version)
            return
        except KeyError:
            pass
        accepted = {
            "name",
            "version",
            "label",
            "description",
            "category",
            "input_ports",
            "output_ports",
            "parameter_schema",
            "supported_geometry_types",
            "supported_crs_modes",
            "execution_backend",
            "risk_level",
            "side_effect_level",
            "idempotent",
            "estimated_cost_class",
            "resource_class",
            "required_permissions",
            "handler",
            "tags",
            "runtime_tool_name",
            "scenario_tags",
            "catalog_domain",
            "catalog_subcategory",
            "provider",
            "source_algorithm_id",
            "provider_version",
            "license",
            "documentation_url",
            "execution_queue",
            "aliases",
        }
        runtime_payload = {key: value for key, value in payload.items() if key in accepted}
        runtime_payload.setdefault(
            "execution_backend",
            "rasterio" if str(payload.get("category")) == "raster" else "geopandas",
        )
        runtime_payload.setdefault(
            "resource_class",
            "memory_heavy" if str(payload.get("category")) == "raster" else "cpu_light",
        )
        runtime_definition = GISToolDefinition.model_validate(runtime_payload | {"enabled": False})
        self.registry.register(runtime_definition)

    def register(self, definition: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
        self.validate(definition)
        algorithm_id = str(definition["name"])
        version = str(definition["version"])
        payload = {**definition}
        payload.setdefault("runtime_tool_name", self._resolve_runtime_tool_name(payload))
        payload.setdefault("scenario_tags", list(_SCENARIO_TAGS.get(str(payload.get("name")), [])))
        default_path = _CATALOG_PATHS.get(str(payload.get("name")), ("空间分析", "通用"))
        payload.setdefault("catalog_domain", default_path[0])
        payload.setdefault("catalog_subcategory", default_path[1])
        payload.setdefault("enabled", False)
        record = {
            "id": algorithm_id,
            "name": algorithm_id,
            "label": str(definition["label"]),
            "description": str(definition.get("description", "")),
            "category": str(definition["category"]),
            "scenario_tags": payload["scenario_tags"],
            "source_type": str(definition.get("source_type", "custom")),
            "owner_id": actor_id,
            "visibility": str(definition.get("visibility", "private")),
            "current_version": version,
            "status": "draft",
            "version": version,
            "definition": payload,
            "handler": str(definition["handler"]),
            "schema_fingerprint": _fingerprint(payload),
            "validation_status": "passed",
            "validation_result": {"valid": True, "errors": [], "warnings": []},
            "runtime_requirements": {
                "execution_backend": definition.get("execution_backend", "local"),
                "resource_class": definition.get("resource_class", "cpu_light"),
                "runtime_status": _runtime_status(payload),
            },
            "published": False,
            "enabled": False,
            "created_by": actor_id,
            "created_at": _now().isoformat(),
            "updated_at": _now().isoformat(),
            "published_at": None,
        }
        if self._postgres:
            try:
                with self._factory()() as session:
                    self._ensure_postgres_seeded(session)
                    if session.get(AlgorithmVersion, f"{algorithm_id}@{version}"):
                        raise AlgorithmConflictError(f"算法版本已存在：{algorithm_id}@{version}")
                    self._ensure_runtime_definition(payload)
                    now = _now()
                    algorithm = session.get(Algorithm, algorithm_id)
                    if algorithm is None:
                        algorithm = Algorithm(
                            id=algorithm_id,
                            label=record["label"],
                            description=record["description"],
                            category=record["category"],
                            scenario_tags=record["scenario_tags"],
                            source_type=record["source_type"],
                            owner_id=actor_id,
                            visibility=record["visibility"],
                            current_version=version,
                            status="draft",
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(algorithm)
                    session.add(
                        AlgorithmVersion(
                            id=f"{algorithm_id}@{version}",
                            algorithm_id=algorithm_id,
                            version=version,
                            definition_json=payload,
                            handler=record["handler"],
                            schema_fingerprint=record["schema_fingerprint"],
                            validation_status="passed",
                            validation_result_json=record["validation_result"],
                            runtime_requirements_json=record["runtime_requirements"],
                            published=False,
                            enabled=False,
                            created_by=actor_id,
                            created_at=now,
                        )
                    )
                    session.add(
                        AlgorithmAuditEvent(
                            id=f"alg_audit_{uuid4().hex}",
                            algorithm_id=algorithm_id,
                            version=version,
                            action="registered",
                            actor_id=actor_id,
                            detail_json={},
                            created_at=now,
                        )
                    )
                    session.commit()
                    return self.get(algorithm_id, version)
            except SQLAlchemyError:
                if self.settings.is_production_runtime:
                    raise
        self._ensure_memory_seeded()
        if (algorithm_id, version) in self._memory_records:
            raise AlgorithmConflictError(f"算法版本已存在：{algorithm_id}@{version}")
        self._ensure_runtime_definition(payload)
        self._memory_records[(algorithm_id, version)] = record
        self._memory_audit.append(
            {
                "id": f"alg_audit_{uuid4().hex}",
                "algorithm_id": algorithm_id,
                "version": version,
                "action": "registered",
                "actor_id": actor_id,
                "detail": {},
                "created_at": record["created_at"],
            }
        )
        return copy.deepcopy(record)

    def publish(self, algorithm_id: str, version: str, *, actor_id: str) -> dict[str, Any]:
        item = self.get(algorithm_id, version)
        if item["validation_status"] != "passed":
            raise AlgorithmValidationError("算法尚未通过契约校验")
        now = _now()
        if self._postgres:
            try:
                with self._factory()() as session:
                    algorithm = session.get(Algorithm, algorithm_id)
                    row = session.get(AlgorithmVersion, f"{algorithm_id}@{version}")
                    if algorithm is None or row is None:
                        raise AlgorithmNotFoundError(algorithm_id)
                    algorithm.current_version = version
                    algorithm.status = "published"
                    algorithm.updated_at = now
                    row.published = True
                    row.enabled = True
                    row.published_at = now
                    session.add(
                        AlgorithmAuditEvent(
                            id=f"alg_audit_{uuid4().hex}",
                            algorithm_id=algorithm_id,
                            version=version,
                            action="published",
                            actor_id=actor_id,
                            detail_json={},
                            created_at=now,
                        )
                    )
                    session.commit()
                    return self.get(algorithm_id, version)
            except SQLAlchemyError:
                if self.settings.is_production_runtime:
                    raise
        record = self._memory_records[(algorithm_id, version)]
        record.update(
            {
                "status": "published",
                "published": True,
                "enabled": True,
                "published_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
        )
        try:
            self.registry.set_enabled(algorithm_id, version, True)
        except (AttributeError, KeyError):
            pass
        self._memory_audit.append(
            {
                "id": f"alg_audit_{uuid4().hex}",
                "algorithm_id": algorithm_id,
                "version": version,
                "action": "published",
                "actor_id": actor_id,
                "detail": {},
                "created_at": now.isoformat(),
            }
        )
        return copy.deepcopy(record)

    def disable(self, algorithm_id: str, version: str, *, actor_id: str) -> dict[str, Any]:
        self.get(algorithm_id, version)
        now = _now()
        if self._postgres:
            try:
                with self._factory()() as session:
                    algorithm = session.get(Algorithm, algorithm_id)
                    row = session.get(AlgorithmVersion, f"{algorithm_id}@{version}")
                    if algorithm is None or row is None:
                        raise AlgorithmNotFoundError(algorithm_id)
                    row.enabled = False
                    algorithm.status = "disabled"
                    algorithm.updated_at = now
                    session.add(
                        AlgorithmAuditEvent(
                            id=f"alg_audit_{uuid4().hex}",
                            algorithm_id=algorithm_id,
                            version=version,
                            action="disabled",
                            actor_id=actor_id,
                            detail_json={},
                            created_at=now,
                        )
                    )
                    session.commit()
                    try:
                        self.registry.set_enabled(algorithm_id, version, False)
                    except (AttributeError, KeyError):
                        pass
                    return self.get(algorithm_id, version)
            except SQLAlchemyError:
                if self.settings.is_production_runtime:
                    raise
        record = self._memory_records[(algorithm_id, version)]
        record.update({"status": "disabled", "enabled": False, "updated_at": now.isoformat()})
        try:
            self.registry.set_enabled(algorithm_id, version, False)
        except (AttributeError, KeyError):
            pass
        self._memory_audit.append(
            {
                "id": f"alg_audit_{uuid4().hex}",
                "algorithm_id": algorithm_id,
                "version": version,
                "action": "disabled",
                "actor_id": actor_id,
                "detail": {},
                "created_at": now.isoformat(),
            }
        )
        return copy.deepcopy(record)


algorithm_catalog = AlgorithmCatalog()
