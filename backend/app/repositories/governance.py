from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunsplit
from uuid import uuid4

from sqlalchemy import create_engine, func, or_, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    AuthSession,
    DataAsset,
    DataSource,
    GovernanceAuditEvent,
    Layer,
    Project,
    ProjectMember,
    Role,
    User,
    WorkflowArtifact,
)
from app.services.layer_style import build_style_metadata

_PUBLIC_FEATURE_TABLES = {
    "stage75_faults",
    "stage75_au_anomaly",
    "hongya_hazard_points",
    "hongya_earthquakes",
    "hongya_osm_roads",
    "hongya_osm_waterways",
    "hongya_admin_boundary_members",
    "zhaoyuan_gold_deposits",
    "zhaoyuan_osm_roads",
    "zhaoyuan_osm_waterways",
    "zhaoyuan_admin_boundary",
    "assam_roads",
    "assam_protected_regions",
    "assam_water_polygons",
    "assam_water_polylines",
    "assam_boundary",
}

_ASSET_TYPE_ALIASES: dict[str, set[str]] = {
    "vector": {"vector", "矢量图层"},
    "raster": {"raster", "栅格图层"},
    "file": {"file", "文件"},
    "service": {"service", "服务"},
}

_ADMIN_ROLE_ALIASES = {"admin", "administrator", "系统管理员", "role_admin"}


def _canonical_asset_type(value: Any) -> str:
    normalized = str(value).strip().lower()
    for canonical, aliases in _ASSET_TYPE_ALIASES.items():
        if normalized in {alias.lower() for alias in aliases}:
            return canonical
    return normalized


def _feature_table_name(metadata: dict[str, Any]) -> str | None:
    raw_table = metadata.get("table")
    if not isinstance(raw_table, str):
        return None
    table = raw_table.rsplit(".", 1)[-1]
    return table if table in _PUBLIC_FEATURE_TABLES else None


def _public_feature_key(metadata: dict[str, Any], style_key: str) -> str | None:
    """Keep the legacy feature key compatible without mislabeling line layers."""

    explicit = metadata.get("feature_key")
    if isinstance(explicit, str) and explicit:
        return explicit
    return {
        "hazards": "deposits",
        "boundary": "boundary",
        "faults": "faults",
        "result": "prediction",
        "gold_deposits": "gold_deposits",
    }.get(style_key)


def _source_crs(metadata: dict[str, Any], asset_metadata: dict[str, Any] | None) -> str | None:
    explicit = metadata.get("source_crs")
    if isinstance(explicit, str) and explicit and explicit != "—":
        return explicit
    if asset_metadata:
        crs = asset_metadata.get("crs") or (
            asset_metadata.get("raster_statistics") or {}
        ).get("crs")
        if isinstance(crs, str) and crs and crs != "—":
            return crs
    if metadata.get("table"):
        return "EPSG:4326"
    return None


def _provenance_payload(metadata: dict[str, Any]) -> dict[str, Any]:
    """Expose explicit provenance/availability fields without leaking storage details.

    Older rows keep these values in ``metadata_json``.  Returning ``None`` for
    unknown values is intentional: the UI must show "server did not provide"
    instead of inventing a demo seed, endpoint, or healthy status.
    """

    raw_bounds = metadata.get("bounds", metadata.get("bbox"))
    if raw_bounds is None:
        raw_bounds = (metadata.get("raster_statistics") or {}).get("bbox")
    bounds: list[float] | None = None
    if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4:
        try:
            values = [float(value) for value in raw_bounds]
            if all(value == value and abs(value) != float("inf") for value in values):
                bounds = values
        except (TypeError, ValueError):
            bounds = None
    elevation = str(metadata.get("elevation_status") or "unconfigured").lower()
    if elevation not in {"available", "unconfigured", "unavailable"}:
        elevation = "unconfigured"
    return {
        "source_type": metadata.get("source_type") or metadata.get("source"),
        "source_description": metadata.get("source_description"),
        "bounds": bounds,
        "status": metadata.get("status") or metadata.get("data_status") or "unknown",
        "degraded": bool(metadata.get("degraded", False)),
        "degraded_reason": metadata.get("degraded_reason"),
        "elevation_status": elevation,
    }


def _service_payload(metadata: dict[str, Any]) -> dict[str, Any]:
    """Return a safe, normalized map-service binding for the public layer API.

    Service URLs are deliberately restricted to HTTP(S).  Credentials, file
    URLs and arbitrary headers remain server-side metadata and are never sent
    to the browser layer renderer.
    """

    raw_type = metadata.get("service_type") or metadata.get("serviceType")
    raw_url = metadata.get("service_url") or metadata.get("serviceUrl")
    service_type = str(raw_type).strip().lower() if raw_type else ""
    service_url = str(raw_url).strip() if raw_url else ""
    if service_type not in {"wms", "wmts", "xyz", "vector_tile"}:
        return {
            "service_type": None,
            "service_url": None,
            "service_layers": None,
            "service_params": {},
            "service_matrix_set": None,
            "service_format": None,
            "service_style": None,
        }
    parsed = urlparse(service_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return {
            "service_type": None,
            "service_url": None,
            "service_layers": None,
            "service_params": {},
            "service_matrix_set": None,
            "service_format": None,
            "service_style": None,
        }
    def is_sensitive_key(value: str) -> bool:
        lowered = value.lower()
        return any(
            marker in lowered
            for marker in (
                "token",
                "secret",
                "password",
                "credential",
                "authorization",
                "api_key",
                "apikey",
            )
        )

    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not is_sensitive_key(key)
    ]
    service_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(query, doseq=True), parsed.fragment)
    )
    params = metadata.get("service_params")
    safe_params: dict[str, str | int | float | bool] = {}
    if isinstance(params, dict):
        for key, value in params.items():
            key_text = str(key)
            key_lower = key_text.lower()
            if is_sensitive_key(key_lower):
                continue
            if isinstance(value, (str, int, float, bool)):
                safe_params[key_text] = value
    return {
        "service_type": service_type,
        "service_url": service_url,
        "service_layers": (
            str(metadata.get("service_layers")) if metadata.get("service_layers") else None
        ),
        "service_params": safe_params,
        "service_matrix_set": (
            str(metadata.get("service_matrix_set"))
            if metadata.get("service_matrix_set")
            else None
        ),
        "service_format": (
            str(metadata.get("service_format")) if metadata.get("service_format") else None
        ),
        "service_style": (
            str(metadata.get("service_style")) if metadata.get("service_style") else None
        ),
    }


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else "—"


class GovernanceRepository:
    """Durable CRUD for entities rendered by the governance-facing frontend."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        resolved_database_url = database_url or self.settings.database_url
        self.engine = create_engine(
            resolved_database_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": self.settings.database_connect_timeout}
            if resolved_database_url.startswith("postgresql")
            else {},
        )
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )
        self.stage4_engine = create_engine(
            self.settings.stage4_database_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": self.settings.database_connect_timeout}
            if self.settings.stage4_database_url.startswith("postgresql")
            else {},
        )

    def _feature_total(self, project_id: str, table: str | None) -> int | None:
        """Read a project-filtered count from the governed PostGIS binding."""

        if table not in _PUBLIC_FEATURE_TABLES:
            return None
        try:
            with self.stage4_engine.connect() as connection:
                return int(
                    connection.execute(
                        text(
                            f'SELECT count(*) FROM "{self.settings.stage4_schema_name}"."{table}" '
                            "WHERE project_id = :project_id"
                        ),
                        {"project_id": project_id},
                    ).scalar_one()
                )
        except Exception:
            # The public layer contract remains usable during a partial
            # dependency outage; the feature endpoint will expose the real
            # error instead of inventing a count.
            return None

    @staticmethod
    def _style_payload(
        *,
        row: Layer,
        metadata: dict[str, Any],
        feature_table: str | None,
        asset_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        feature_key = metadata.get("feature_key")
        return build_style_metadata(
            layer_id=row.id,
            name=row.name,
            category=str(metadata.get("category", "项目图层")),
            layer_type=str(row.layer_type),
            geometry_type=metadata.get("geometry_type"),
            feature_key=feature_key,
            explicit_style_key=metadata.get("style_key"),
            is_ai=bool(metadata.get("is_ai", False)),
            metadata={
                **metadata,
                "feature_endpoint": metadata.get("feature_endpoint") or feature_table,
            },
            asset_metadata=asset_metadata,
        )

    @staticmethod
    def _project_dict(session: Session, project: Project) -> dict[str, Any]:
        metadata = dict(project.metadata_json or {})
        member_count = (
            session.scalar(
                select(func.count(ProjectMember.id)).where(ProjectMember.project_id == project.id)
            )
            or 0
        )
        return {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "status": project.status,
            "updated_at": _iso(project.updated_at),
            "type": metadata.get("type", "—"),
            "member_count": int(member_count),
            "color": metadata.get("color", "#2f80ed"),
            "bbox": metadata.get("bbox_wgs84"),
        }

    def list_projects(
        self,
        keyword: str | None = None,
        project_ids: list[str] | None = None,
        *,
        project_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            statement = select(Project).order_by(Project.updated_at.desc(), Project.id)
            if keyword:
                pattern = f"%{keyword.strip()}%"
                statement = statement.where(
                    or_(Project.name.ilike(pattern), Project.description.ilike(pattern))
                )
            if project_ids is not None:
                statement = statement.where(Project.id.in_(project_ids))
            if status:
                statement = statement.where(Project.status == status.strip())
            if project_type:
                statement = statement.where(
                    Project.metadata_json["type"].as_string() == project_type.strip()
                )
            return [self._project_dict(session, item) for item in session.scalars(statement)]

    def list_project_ids_for_user(self, user_id: str) -> list[str]:
        with self.session_factory() as session:
            return list(
                session.scalars(
                    select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
                )
            )

    def get_project_member_role(self, *, user_id: str, project_id: str) -> str | None:
        with self.session_factory() as session:
            member = session.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.user_id == user_id,
                )
            )
            return member.role if member else None

    def list_project_members(self, project_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.execute(
                select(ProjectMember, User)
                .join(User, User.id == ProjectMember.user_id)
                .where(ProjectMember.project_id == project_id)
                .order_by(User.name, User.id)
            ).all()
            return [
                {
                    "user_id": member.user_id,
                    "name": user.name,
                    "email": user.email,
                    "role": member.role,
                }
                for member, user in rows
            ]

    def upsert_project_member(
        self, project_id: str, user_id: str, role: str
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            user = session.get(User, user_id)
            if user is None or session.get(Project, project_id) is None:
                return None
            member = session.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.user_id == user_id,
                )
            )
            if member is None:
                member = ProjectMember(project_id=project_id, user_id=user_id, role=role)
                session.add(member)
            else:
                member.role = role
            session.commit()
            return {
                "user_id": user.id,
                "name": user.name,
                "email": user.email,
                "role": member.role,
            }

    def remove_project_member(self, project_id: str, user_id: str) -> bool:
        with self.session_factory() as session:
            member = session.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.user_id == user_id,
                )
            )
            if member is None:
                return False
            session.delete(member)
            session.commit()
            return True

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(Project, project_id)
            return self._project_dict(session, item) if item else None

    def create_project(
        self, payload: dict[str, Any], owner_user_id: str | None = None
    ) -> dict[str, Any]:
        now = _now()
        project = Project(
            id=f"project_{uuid4().hex[:12]}",
            name=payload["name"],
            description=payload.get("description", ""),
            status="active",
            updated_at=now,
            metadata_json={
                "type": payload.get("type", "找矿预测"),
                "color": payload.get("color", "#2f80ed"),
            },
        )
        with self.session_factory() as session:
            session.add(project)
            if owner_user_id:
                session.add(
                    ProjectMember(project_id=project.id, user_id=owner_user_id, role="owner")
                )
            session.commit()
            return self._project_dict(session, project)

    def update_project(self, project_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        with self.session_factory() as session:
            project = session.get(Project, project_id)
            if project is None:
                return None
            metadata = dict(project.metadata_json or {})
            for key in ("type", "color"):
                if key in changes:
                    metadata[key] = changes.pop(key)
            for key, value in changes.items():
                if hasattr(project, key) and value is not None:
                    setattr(project, key, value)
            project.metadata_json = metadata
            project.updated_at = _now()
            session.commit()
            return self._project_dict(session, project)

    def archive_project(self, project_id: str) -> dict[str, Any] | None:
        return self.update_project(project_id, {"status": "archived"})

    def get_layers(self, project_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(Layer).where(Layer.project_id == project_id).order_by(Layer.name)
            ).all()
            groups: dict[str, dict[str, Any]] = {}
            for row in rows:
                metadata = dict(row.metadata_json or {})
                feature_table = _feature_table_name(metadata)
                raster_asset_id = metadata.get("asset_id") if row.layer_type == "raster" else None
                raster_endpoint = metadata.get("raster_endpoint")
                asset_metadata: dict[str, Any] | None = None
                if isinstance(raster_asset_id, str) and raster_asset_id:
                    asset = session.get(DataAsset, raster_asset_id)
                    if asset is not None and asset.project_id == project_id:
                        raster_endpoint = f"/api/v1/data/{raster_asset_id}/download"
                        asset_metadata = dict(asset.metadata_json or {})
                category = str(metadata.get("category", "项目图层"))
                style = self._style_payload(
                    row=row,
                    metadata=metadata,
                    feature_table=feature_table,
                    asset_metadata=asset_metadata,
                )
                group = groups.setdefault(
                    category,
                    {"id": f"group_{project_id}_{len(groups)}", "name": category, "children": []},
                )
                group["children"].append(
                    {
                        "id": row.id,
                        "name": row.name,
                        "type": row.layer_type,
                        "geometry_type": metadata.get("geometry_type"),
                        "visible": row.visible,
                        "opacity": float(metadata.get("opacity", 1.0)),
                        "source": metadata.get("source", "postgresql"),
                        "project_id": project_id,
                        "category": category,
                        "is_ai": bool(metadata.get("is_ai", False)),
                        "feature_endpoint": metadata.get("feature_endpoint")
                        or (
                            f"/api/v1/projects/{project_id}/layers/{row.id}/features"
                            if feature_table or metadata.get("gpkg_layer")
                            else None
                        ),
                        "feature_key": metadata.get("feature_key")
                        or _public_feature_key(metadata, style["style_key"]),
                        "raster_endpoint": raster_endpoint,
                        **style,
                        "feature_total": self._feature_total(project_id, feature_table)
                        if feature_table
                        else metadata.get("feature_count"),
                        "source_crs": _source_crs(metadata, asset_metadata),
                        **_provenance_payload(
                            {**metadata, "source": metadata.get("source", "postgresql")}
                        ),
                        "workflow_id": metadata.get("workflow_id"),
                        "workflow_run_id": metadata.get("workflow_run_id"),
                        "output_level": metadata.get("output_level"),
                        "is_final": metadata.get("is_final"),
                        **_service_payload(metadata),
                    }
                )
            return {"groups": list(groups.values()), "project_id": project_id}

    def get_layer(self, project_id: str, layer_id: str) -> dict[str, Any] | None:
        """Return the public contract for one layer without exposing storage details."""

        with self.session_factory() as session:
            layer = session.scalar(
                select(Layer).where(Layer.id == layer_id, Layer.project_id == project_id)
            )
            if layer is None:
                return None
            metadata = dict(layer.metadata_json or {})
            feature_table = _feature_table_name(metadata)
            raster_asset_id = metadata.get("asset_id") if layer.layer_type == "raster" else None
            raster_endpoint = metadata.get("raster_endpoint")
            if isinstance(raster_asset_id, str) and raster_asset_id:
                asset = session.get(DataAsset, raster_asset_id)
                if asset is not None and asset.project_id == project_id:
                    raster_endpoint = f"/api/v1/data/{raster_asset_id}/download"
            return {
                "id": layer.id,
                "project_id": layer.project_id,
                "name": layer.name,
                "type": layer.layer_type,
                "geometry_type": metadata.get("geometry_type"),
                "feature_endpoint": metadata.get("feature_endpoint")
                or (
                    f"/api/v1/projects/{project_id}/layers/{layer_id}/features"
                    if feature_table or metadata.get("gpkg_layer")
                    else None
                ),
                "feature_table": feature_table,
                "artifact_id": metadata.get("artifact_id"),
                "workflow_id": metadata.get("workflow_id"),
                "workflow_run_id": metadata.get("workflow_run_id"),
                "output_level": metadata.get("output_level"),
                "raster_endpoint": raster_endpoint,
                "asset_id": metadata.get("asset_id"),
                "gpkg_layer": metadata.get("gpkg_layer"),
                "source_crs": metadata.get("source_crs"),
                **_provenance_payload({**metadata, "source": metadata.get("source", "postgresql")}),
            }

    def get_layer_data_binding(self, project_id: str, layer_id: str) -> dict[str, Any] | None:
        """Return the server-side binding for a project layer.

        The frontend receives only a stable feature endpoint.  The physical
        table name remains a governance-side value and is never accepted from
        the request URL.
        """

        with self.session_factory() as session:
            layer = session.scalar(
                select(Layer).where(Layer.id == layer_id, Layer.project_id == project_id)
            )
            if layer is None:
                return None
            metadata = dict(layer.metadata_json or {})
            table = _feature_table_name(metadata)
            if table is None:
                return None
            return {
                "project_id": project_id,
                "layer_id": layer_id,
                "table": table,
                "data_source_id": metadata.get("data_source_id"),
                "geometry_type": metadata.get("geometry_type"),
            }

    def get_workflow_layer_binding(self, project_id: str, layer_id: str) -> dict[str, Any] | None:
        """Return a fail-closed binding for loading a project layer in GIS Worker.

        This is intentionally narrower than the public layer contract.  It only
        returns physical storage details that are validated against the
        server-side governance tables and the project scope.  Callers must not
        substitute values supplied by a client for ``table`` or ``asset_id``.
        """

        with self.session_factory() as session:
            layer = session.scalar(
                select(Layer).where(Layer.id == layer_id, Layer.project_id == project_id)
            )
            if layer is None:
                return None
            metadata = dict(layer.metadata_json or {})
            layer_type = str(layer.layer_type).lower()
            table = _feature_table_name(metadata)
            if table and layer_type in {"point", "vector", "line", "polygon"}:
                source_id = metadata.get("data_source_id")
                source = session.get(DataSource, source_id) if isinstance(source_id, str) else None
                if source is None or source.status != "active" or not source.read_only:
                    return None
                scope = list(source.project_scope_json or [])
                if scope and project_id not in scope:
                    return None
                return {
                    "project_id": project_id,
                    "layer_id": layer_id,
                    "name": layer.name,
                    "layer_type": "vector",
                    "geometry_type": metadata.get("geometry_type"),
                    "crs": metadata.get("crs") or "EPSG:4326",
                    "storage_kind": "postgis",
                    "schema": self.settings.stage4_schema_name,
                    "table": table,
                    "data_source_id": source.id,
                }
            artifact_id = metadata.get("artifact_id")
            if isinstance(artifact_id, str) and artifact_id:
                artifact = session.get(WorkflowArtifact, artifact_id)
                if artifact is None or artifact.project_id != project_id:
                    return None
                return {
                    "project_id": project_id,
                    "layer_id": layer_id,
                    "name": layer.name,
                    "layer_type": str(layer.layer_type),
                    "geometry_type": metadata.get("geometry_type") or artifact.geometry_type,
                    "crs": metadata.get("source_crs") or artifact.crs,
                    "storage_kind": "artifact",
                    "artifact_id": artifact.id,
                    "format": artifact.format,
                    "storage_uri": artifact.storage_uri,
                    "metadata": dict(artifact.metadata_json or {}),
                }
            asset_id = metadata.get("asset_id") if layer_type == "raster" else None
            if isinstance(asset_id, str) and asset_id:
                asset = session.get(DataAsset, asset_id)
                if asset is None or asset.project_id != project_id:
                    return None
                asset_metadata = dict(asset.metadata_json or {})
                return {
                    "project_id": project_id,
                    "layer_id": layer_id,
                    "name": layer.name,
                    "layer_type": "raster",
                    "geometry_type": "Raster",
                    "storage_kind": "asset",
                    "asset_id": asset.id,
                    "filename": asset_metadata.get("filename"),
                    "metadata": asset_metadata,
                }
            return None

    def update_layer(
        self, project_id: str, layer_id: str, changes: dict[str, Any]
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            layer = session.scalar(
                select(Layer).where(Layer.id == layer_id, Layer.project_id == project_id)
            )
            if layer is None:
                return None
            metadata = dict(layer.metadata_json or {})
            feature_table = _feature_table_name(metadata)
            raster_asset_id = metadata.get("asset_id") if layer.layer_type == "raster" else None
            raster_endpoint = metadata.get("raster_endpoint")
            asset_metadata: dict[str, Any] | None = None
            if isinstance(raster_asset_id, str) and raster_asset_id:
                asset = session.get(DataAsset, raster_asset_id)
                if asset is not None and asset.project_id == project_id:
                    raster_endpoint = f"/api/v1/data/{raster_asset_id}/download"
                    asset_metadata = dict(asset.metadata_json or {})
            if changes.get("visible") is not None:
                layer.visible = bool(changes["visible"])
            if changes.get("opacity") is not None:
                metadata["opacity"] = float(changes["opacity"])
            layer.metadata_json = metadata
            session.commit()
            style = self._style_payload(
                row=layer,
                metadata=metadata,
                feature_table=feature_table,
                asset_metadata=asset_metadata,
            )
            return {
                "id": layer.id,
                "project_id": layer.project_id,
                "name": layer.name,
                "type": layer.layer_type,
                "geometry_type": metadata.get("geometry_type"),
                "visible": layer.visible,
                "opacity": float(metadata.get("opacity", 1.0)),
                "source": metadata.get("source", "postgresql"),
                "category": metadata.get("category", "项目图层"),
                "is_ai": bool(metadata.get("is_ai", False)),
                "feature_endpoint": metadata.get("feature_endpoint")
                or (
                    f"/api/v1/projects/{project_id}/layers/{layer_id}/features"
                    if feature_table or metadata.get("gpkg_layer")
                    else None
                ),
                "feature_key": metadata.get("feature_key")
                or _public_feature_key(metadata, style["style_key"]),
                "raster_endpoint": raster_endpoint,
                **style,
                "feature_total": self._feature_total(project_id, feature_table),
                "source_crs": _source_crs(metadata, asset_metadata),
                **_provenance_payload({**metadata, "source": metadata.get("source", "postgresql")}),
                **_service_payload(metadata),
            }

    @staticmethod
    def _asset_dict(session: Session, asset: DataAsset) -> dict[str, Any]:
        metadata = dict(asset.metadata_json or {})
        project = session.get(Project, asset.project_id) if asset.project_id else None
        return {
            "id": asset.id,
            "name": asset.name,
            "type": _canonical_asset_type(asset.asset_type),
            "source": asset.source,
            "project": project.name if project else "—",
            "project_id": asset.project_id,
            "crs": metadata.get("crs", "—"),
            "updated_at": _iso(asset.updated_at),
            "owner": metadata.get("owner", "—"),
            "status": asset.status,
            "tags": list(metadata.get("tags", [])),
            "size": metadata.get("size", "—"),
            "filename": metadata.get("filename"),
            "content_type": metadata.get("content_type"),
            "size_bytes": int(metadata.get("size_bytes", 0) or 0),
            "checksum": metadata.get("checksum"),
            "storage_uri": metadata.get("storage_uri"),
            "preview_available": bool(metadata.get("preview_available", False)),
            "is_demo": bool(metadata.get("is_demo", False)),
            "seed_version": metadata.get("seed_version"),
            "source_type": metadata.get("source_type") or metadata.get("source"),
            "source_description": metadata.get("source_description"),
            "degraded": bool(metadata.get("degraded", False)),
            "degraded_reason": metadata.get("degraded_reason"),
        }

    def list_data(
        self,
        keyword: str | None,
        asset_type: str | None,
        source: str | None,
        project_id: str | None,
        status: str | None,
        project_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            statement = select(DataAsset).order_by(DataAsset.updated_at.desc(), DataAsset.id)
            conditions = []
            if keyword:
                conditions.append(DataAsset.name.ilike(f"%{keyword.strip()}%"))
            if asset_type:
                canonical_type = _canonical_asset_type(asset_type)
                conditions.append(
                    DataAsset.asset_type.in_(_ASSET_TYPE_ALIASES.get(canonical_type, {asset_type}))
                )
            if source:
                conditions.append(DataAsset.source == source)
            if project_id:
                conditions.append(DataAsset.project_id == project_id)
            if project_ids is not None:
                conditions.append(DataAsset.project_id.in_(project_ids))
            if status:
                conditions.append(DataAsset.status == status)
            if conditions:
                statement = statement.where(*conditions)
            return [self._asset_dict(session, item) for item in session.scalars(statement)]

    def get_data(self, asset_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(DataAsset, asset_id)
            return self._asset_dict(session, item) if item else None

    def data_summary(self, project_ids: list[str] | None = None) -> dict[str, int]:
        with self.session_factory() as session:
            statement = select(DataAsset.asset_type, func.count(DataAsset.id)).group_by(
                DataAsset.asset_type
            )
            if project_ids is not None:
                statement = statement.where(DataAsset.project_id.in_(project_ids))
            rows = session.execute(statement).all()
            counts: dict[str, int] = {}
            for asset_type, total in rows:
                canonical_type = _canonical_asset_type(asset_type)
                counts[canonical_type] = counts.get(canonical_type, 0) + int(total)
            return {
                "total": sum(counts.values()),
                "vector": counts.get("vector", 0),
                "raster": counts.get("raster", 0),
                "files": counts.get("file", 0),
                "services": counts.get("service", 0),
            }

    def create_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        asset = DataAsset(
            id=f"asset_{uuid4().hex[:12]}",
            name=payload["name"],
            asset_type=_canonical_asset_type(payload["type"]),
            source=payload["source"],
            project_id=payload["project_id"],
            status="published",
            metadata_json={"crs": payload.get("crs", "—"), "tags": payload.get("tags", [])},
            updated_at=now,
        )
        with self.session_factory() as session:
            session.add(asset)
            session.commit()
            return self._asset_dict(session, asset)

    def update_data(self, asset_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        changes = dict(changes)
        with self.session_factory() as session:
            asset = session.get(DataAsset, asset_id)
            if asset is None:
                return None
            metadata = dict(asset.metadata_json or {})
            file_metadata = changes.pop("file_metadata", None)
            if isinstance(file_metadata, dict):
                metadata.update(file_metadata)
            for key in ("crs", "tags"):
                if key in changes:
                    metadata[key] = changes.pop(key)
            for key, value in changes.items():
                target = "asset_type" if key == "type" else key
                if hasattr(asset, target) and value is not None:
                    setattr(
                        asset,
                        target,
                        _canonical_asset_type(value) if target == "asset_type" else value,
                    )
            asset.metadata_json = metadata
            asset.updated_at = _now()
            session.commit()
            return self._asset_dict(session, asset)

    def delete_data(self, asset_id: str) -> bool:
        with self.session_factory() as session:
            asset = session.get(DataAsset, asset_id)
            if asset is None:
                return False
            session.delete(asset)
            session.commit()
            return True

    @staticmethod
    def _source_dict(source: DataSource) -> dict[str, Any]:
        return {
            "id": source.id,
            "name": source.name,
            "type": source.source_type,
            "status": source.status,
            "read_only": source.read_only,
            "project_scope": list(source.project_scope_json or []),
            "created_at": source.created_at,
            "updated_at": source.updated_at,
            "connection_ref": source.connection_ref,
        }

    def list_data_sources(self) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            return [
                self._source_dict(item)
                for item in session.scalars(select(DataSource).order_by(DataSource.name))
            ]

    def get_data_source(self, source_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(DataSource, source_id)
            return self._source_dict(item) if item else None

    def create_data_source(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        source = DataSource(
            id=f"source_{uuid4().hex[:12]}",
            name=payload["name"],
            source_type=payload["type"],
            connection_ref=payload["connection_ref"],
            status="active",
            read_only=payload.get("read_only", True),
            project_scope_json=payload.get("project_scope", []),
            created_at=now,
            updated_at=now,
        )
        with self.session_factory() as session:
            session.add(source)
            session.commit()
            return self._source_dict(source)

    def update_data_source(self, source_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        with self.session_factory() as session:
            source = session.get(DataSource, source_id)
            if source is None:
                return None
            mapping = {"type": "source_type", "project_scope": "project_scope_json"}
            for key, value in changes.items():
                if value is not None and hasattr(source, mapping.get(key, key)):
                    setattr(source, mapping.get(key, key), value)
            source.updated_at = _now()
            session.commit()
            return self._source_dict(source)

    def delete_data_source(self, source_id: str) -> bool:
        with self.session_factory() as session:
            source = session.get(DataSource, source_id)
            if source is None:
                return False
            session.delete(source)
            session.commit()
            return True

    @staticmethod
    def _user_dict(user: User) -> dict[str, Any]:
        return {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "status": user.status,
            "last_login": _iso(user.last_login),
        }

    def list_users(self) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            return [
                self._user_dict(item) for item in session.scalars(select(User).order_by(User.name))
            ]

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(User, user_id)
            return self._user_dict(item) if item else None

    def get_user_auth(self, identifier: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.scalar(
                select(User).where(
                    or_(User.id == identifier, User.email == identifier, User.name == identifier)
                )
            )
            if item is None:
                return None
            return {
                **self._user_dict(item),
                "password_hash": item.password_hash,
                "created_at": _iso(item.created_at),
            }

    def touch_user_login(self, user_id: str, when: datetime | None = None) -> None:
        with self.session_factory() as session:
            item = session.get(User, user_id)
            if item is None:
                return
            item.last_login = when or _now()
            session.commit()

    def create_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        user = User(
            id=f"user_{uuid4().hex[:12]}",
            name=payload["name"],
            email=payload["email"],
            role=payload["role"],
            status=payload.get("status", "enabled"),
            password_hash=payload.get("password_hash"),
            created_at=_now(),
        )
        with self.session_factory() as session:
            session.add(user)
            project_ids = {
                str(project_id).strip()
                for project_id in payload.get("project_ids", [])
                if str(project_id).strip()
            }
            if project_ids:
                existing_projects = set(
                    session.scalars(select(Project.id).where(Project.id.in_(project_ids)))
                )
                project_role = str(payload.get("project_role", "viewer"))
                session.flush()
                session.add_all(
                    [
                        ProjectMember(project_id=project_id, user_id=user.id, role=project_role)
                        for project_id in existing_projects
                    ]
                )
            session.commit()
            return self._user_dict(user)

    def upsert_auth_user(
        self,
        user_id: str,
        name: str,
        email: str,
        role: str,
        password_hash: str,
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            user = session.get(User, user_id) or session.scalar(
                select(User).where(User.email == email)
            )
            if user is None:
                user = User(
                    id=user_id,
                    name=name,
                    email=email,
                    role=role,
                    status="enabled",
                    password_hash=password_hash,
                    created_at=_now(),
                )
                session.add(user)
            else:
                user.name = name
                user.email = email
                user.role = role
                user.status = "enabled"
                user.password_hash = password_hash
                user.created_at = user.created_at or _now()
            session.commit()
            return self._user_dict(user)

    def create_auth_session(
        self,
        user_id: str,
        session_id: str,
        refresh_token_hash: str,
        expires_at: datetime,
    ) -> None:
        now = _now()
        with self.session_factory() as session:
            session.add(
                AuthSession(
                    id=session_id,
                    user_id=user_id,
                    refresh_token_hash=refresh_token_hash,
                    created_at=now,
                    last_used_at=now,
                    expires_at=expires_at,
                )
            )
            session.commit()

    def get_auth_session(self, session_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(AuthSession, session_id)
            if item is None:
                return None
            return {
                "id": item.id,
                "user_id": item.user_id,
                "refresh_token_hash": item.refresh_token_hash,
                "created_at": item.created_at,
                "last_used_at": item.last_used_at,
                "expires_at": item.expires_at,
                "revoked_at": item.revoked_at,
            }

    def get_auth_session_by_hash(self, refresh_token_hash: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.scalar(
                select(AuthSession).where(AuthSession.refresh_token_hash == refresh_token_hash)
            )
            if item is None:
                return None
            return {
                "id": item.id,
                "user_id": item.user_id,
                "refresh_token_hash": item.refresh_token_hash,
                "created_at": item.created_at,
                "last_used_at": item.last_used_at,
                "expires_at": item.expires_at,
                "revoked_at": item.revoked_at,
            }

    def touch_auth_session(self, session_id: str, when: datetime | None = None) -> None:
        with self.session_factory() as session:
            item = session.get(AuthSession, session_id)
            if item is None:
                return
            item.last_used_at = when or _now()
            session.commit()

    def revoke_auth_session(self, session_id: str, when: datetime | None = None) -> None:
        with self.session_factory() as session:
            item = session.get(AuthSession, session_id)
            if item is None:
                return
            item.revoked_at = when or _now()
            session.commit()

    def update_user_password(self, user_id: str, password_hash: str) -> bool:
        with self.session_factory() as session:
            item = session.get(User, user_id)
            if item is None:
                return False
            item.password_hash = password_hash
            session.commit()
            return True

    def update_user(self, user_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        return self.update_user_as(user_id, changes)

    def update_user_as(
        self,
        user_id: str,
        changes: dict[str, Any],
        *,
        actor_user_id: str | None = None,
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            next_role = str(changes.get("role", user.role))
            next_status = str(changes.get("status", user.status))
            if actor_user_id == user_id and (
                next_status != "enabled" or not self._is_admin_role(session, next_role)
            ):
                raise ValueError("当前登录用户不能停用或降级自己的账号")
            if self._is_admin_role(session, user.role) and (
                next_status != "enabled" or not self._is_admin_role(session, next_role)
            ):
                admin_count = self._enabled_admin_count(session)
                if admin_count <= 1:
                    raise ValueError("系统至少需要保留一名启用状态的系统管理员")
            for key, value in changes.items():
                if value is not None and hasattr(user, key):
                    setattr(user, key, value)
            session.commit()
            return self._user_dict(user)

    def archive_user(
        self, user_id: str, *, actor_user_id: str | None = None
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            if actor_user_id and actor_user_id == user_id:
                raise ValueError("当前登录用户不能停用自己的账号")
            if self._is_admin_role(session, user.role) and self._enabled_admin_count(session) <= 1:
                raise ValueError("系统至少需要保留一名启用状态的系统管理员")
            user.status = "disabled"
            session.commit()
            return self._user_dict(user)

    @staticmethod
    def _is_admin_role(session: Session, role: str) -> bool:
        if role in _ADMIN_ROLE_ALIASES:
            return True
        item = session.scalar(select(Role).where(or_(Role.id == role, Role.name == role)))
        return bool(item and "*" in set(item.permissions_json or []))

    def _enabled_admin_count(self, session: Session) -> int:
        return sum(
            1
            for item in session.scalars(select(User).where(User.status == "enabled"))
            if self._is_admin_role(session, item.role)
        )

    @staticmethod
    def _role_dict(session: Session, role: Role) -> dict[str, Any]:
        users = (
            session.scalar(
                select(func.count(User.id)).where(or_(User.role == role.id, User.role == role.name))
            )
            or 0
        )
        return {
            "id": role.id,
            "name": role.name,
            "description": role.description,
            "users": int(users),
            "permissions": list(role.permissions_json or []),
        }

    def list_roles(self) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            return [
                self._role_dict(session, item)
                for item in session.scalars(select(Role).order_by(Role.name))
            ]

    def get_role(self, role_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(Role, role_id)
            return self._role_dict(session, item) if item else None

    def create_role(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        role = Role(
            id=f"role_{uuid4().hex[:12]}",
            name=payload["name"],
            description=payload.get("description", ""),
            permissions_json=payload.get("permissions", []),
            created_at=now,
            updated_at=now,
        )
        with self.session_factory() as session:
            session.add(role)
            session.commit()
            return self._role_dict(session, role)

    def update_role(self, role_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        return self.update_role_as(role_id, changes)

    def update_role_as(
        self,
        role_id: str,
        changes: dict[str, Any],
        *,
        actor_user_id: str | None = None,
    ) -> dict[str, Any] | None:
        del actor_user_id
        with self.session_factory() as session:
            role = session.get(Role, role_id)
            if role is None:
                return None
            next_permissions = changes.get("permissions", role.permissions_json or [])
            current_is_admin = self._is_admin_role(
                session, role.id
            ) or self._is_admin_role(session, role.name)
            next_is_admin = (
                role.id in _ADMIN_ROLE_ALIASES
                or role.name in _ADMIN_ROLE_ALIASES
                or "*" in set(next_permissions)
            )
            if current_is_admin and not next_is_admin:
                assigned_enabled = session.scalar(
                    select(func.count(User.id)).where(
                        User.status == "enabled",
                        or_(User.role == role.id, User.role == role.name),
                    )
                ) or 0
                if self._enabled_admin_count(session) <= int(assigned_enabled):
                    raise ValueError("系统至少需要保留一名启用状态的系统管理员")
            mapping = {"permissions": "permissions_json"}
            for key, value in changes.items():
                target = mapping.get(key, key)
                if value is not None and hasattr(role, target):
                    setattr(role, target, value)
            role.updated_at = _now()
            session.commit()
            return self._role_dict(session, role)

    def delete_role(self, role_id: str) -> bool | None:
        with self.session_factory() as session:
            role = session.get(Role, role_id)
            if role is None:
                return None
            if role.id == "role_admin" or role.name == "系统管理员":
                raise ValueError("系统管理员角色不能删除")
            users = session.scalar(
                select(func.count(User.id)).where(or_(User.role == role.id, User.role == role.name))
            ) or 0
            if users:
                raise ValueError("角色仍被用户引用，不能删除")
            session.delete(role)
            session.commit()
            return True

    def record_governance_audit(
        self,
        *,
        actor_user_id: str,
        action: str,
        entity_type: str,
        entity_id: str,
        fields: list[str] | None = None,
    ) -> None:
        """Persist only redacted field metadata, never credentials or payload values."""

        with self.session_factory() as session:
            session.add(
                GovernanceAuditEvent(
                    id=f"gov_audit_{uuid4().hex[:24]}",
                    actor_user_id=actor_user_id,
                    action=action,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    changes_json={"fields": sorted(set(fields or []))},
                    created_at=_now(),
                )
            )
            session.commit()
