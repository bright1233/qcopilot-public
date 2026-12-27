"""Resolve governed project layers into real GIS Worker inputs.

The API uses descriptors for validation and the Celery worker uses the same
server-produced metadata to load PostGIS/GeoTIFF data.  No client supplied
path, table name, or connection string is used for physical reads.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.repositories.governance import GovernanceRepository
from app.services.data_asset_storage import DataAssetStorage
from app.workflow.data_nodes import data_layer_id
from app.workflow.schemas import LayerDescriptor, RasterMetadata, WorkflowDefinition


def workflow_layer_ids(definition: WorkflowDefinition) -> list[str]:
    """Return unique direct layer references in deterministic definition order."""

    result: list[str] = []
    seen: set[str] = set()
    for node in definition.nodes:
        data_id = data_layer_id(node)
        if data_id and data_id not in seen:
            seen.add(data_id)
            result.append(data_id)
        for binding in node.inputs.values():
            layer_id = binding.layer_id
            if layer_id and layer_id not in seen:
                seen.add(layer_id)
                result.append(layer_id)
    for item in definition.inputs:
        if item.layer and item.layer.id not in seen:
            seen.add(item.layer.id)
            result.append(item.layer.id)
    return result


class ProjectLayerInputResolver:
    """Resolve and, in a worker, load only governed project layer data."""

    def __init__(
        self,
        governance: GovernanceRepository | None = None,
        *,
        stage4_database_url: str | None = None,
        asset_root: str | Path | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.governance = governance or GovernanceRepository(settings=self.settings)
        self.stage4_database_url = stage4_database_url or self.settings.stage4_database_url
        self.asset_root = Path(asset_root or self.settings.data_asset_root or ".")

    def resolve_descriptors(
        self, project_id: str, layer_ids: Iterable[str]
    ) -> list[LayerDescriptor]:
        descriptors: list[LayerDescriptor] = []
        for layer_id in layer_ids:
            binding = self.governance.get_workflow_layer_binding(project_id, layer_id)
            if binding is None:
                raise ValueError(
                    f"project layer is unavailable for workflow execution: {layer_id}"
                )
            if binding["storage_kind"] == "postgis":
                descriptors.append(self._postgis_descriptor(binding))
            elif binding["storage_kind"] == "asset":
                descriptors.append(self._raster_descriptor(binding))
            elif binding["storage_kind"] == "artifact":
                descriptors.append(self._artifact_descriptor(binding))
            else:  # pragma: no cover - repository currently returns only allowlisted kinds.
                raise ValueError(f"unsupported governed storage kind: {binding['storage_kind']}")
        return descriptors

    def load(self, descriptor: LayerDescriptor, project_id: str) -> Any:
        if descriptor.project_id != project_id:
            raise ValueError(f"project layer scope mismatch: {descriptor.id}")
        metadata = descriptor.metadata
        storage_kind = metadata.get("storage_kind")
        binding = self.governance.get_workflow_layer_binding(project_id, descriptor.id)
        if binding is None:
            raise ValueError(f"project layer is no longer available: {descriptor.id}")
        if storage_kind != binding["storage_kind"]:
            raise ValueError(f"project layer storage binding changed: {descriptor.id}")
        if storage_kind == "postgis":
            if metadata.get("table") != binding.get("table"):
                raise ValueError(f"project layer table binding changed: {descriptor.id}")
            return self._load_postgis(binding, project_id)
        if storage_kind == "asset":
            if metadata.get("asset_id") != binding.get("asset_id"):
                raise ValueError(f"project layer asset binding changed: {descriptor.id}")
            return self._load_raster(binding)
        if storage_kind == "artifact":
            return self._load_artifact(binding)
        raise ValueError(f"unsupported project layer storage: {descriptor.id}")

    def _postgis_descriptor(self, binding: dict[str, Any]) -> LayerDescriptor:
        table = str(binding["table"])
        schema = str(binding["schema"])
        fields: dict[str, str] = {}
        feature_count: int | None = None
        with build_engine(self.stage4_database_url).connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = :schema_name AND table_name = :table_name
                    ORDER BY ordinal_position
                    """
                ),
                {"schema_name": schema, "table_name": table},
            ).all()
            fields = {
                str(name): str(data_type)
                for name, data_type in rows
                if str(name) not in {"geom", "project_id"}
            }
            feature_count = int(
                connection.execute(
                    text(
                        f'SELECT count(*) FROM "{schema}"."{table}" '
                        "WHERE project_id = :project_id"
                    ),
                    {"project_id": binding["project_id"]},
                ).scalar_one()
            )
        return LayerDescriptor(
            id=binding["layer_id"],
            project_id=binding["project_id"],
            name=binding["name"],
            layer_type="vector",
            geometry_type=binding.get("geometry_type"),
            crs=str(binding.get("crs") or "EPSG:4326"),
            format="postgis",
            storage_uri=f"postgis://{schema}/{table}",
            feature_count=feature_count,
            fields=fields,
            metadata={
                "storage_kind": "postgis",
                "schema": schema,
                "table": table,
                "data_source_id": binding.get("data_source_id"),
                "read_only": True,
            },
        )

    def _raster_descriptor(self, binding: dict[str, Any]) -> LayerDescriptor:
        asset_id = str(binding["asset_id"])
        path = self._asset_path(asset_id, binding.get("filename"))
        try:
            import rasterio
        except ImportError as exc:  # pragma: no cover - runtime dependency probe.
            raise RuntimeError("Rasterio is required to resolve a governed raster layer") from exc
        with rasterio.open(path) as dataset:
            crs = dataset.crs.to_string() if dataset.crs else None
            bbox = [
                dataset.bounds.left,
                dataset.bounds.bottom,
                dataset.bounds.right,
                dataset.bounds.top,
            ]
            raster = RasterMetadata(
                width=dataset.width,
                height=dataset.height,
                band_count=dataset.count,
                dtype=str(dataset.dtypes[0]),
                nodata=dataset.nodata,
                resolution_x=abs(float(dataset.transform.a)),
                resolution_y=abs(float(dataset.transform.e)),
                crs=crs,
                transform=[float(item) for item in dataset.transform[:6]],
                bbox=bbox,
            )
        return LayerDescriptor(
            id=binding["layer_id"],
            project_id=binding["project_id"],
            name=binding["name"],
            layer_type="raster",
            geometry_type="Raster",
            crs=crs,
            format="geotiff",
            storage_uri=f"data-asset://{asset_id}",
            bbox=bbox,
            raster=raster,
            metadata={
                "storage_kind": "asset",
                "asset_id": asset_id,
                "filename": binding.get("filename"),
                "read_only": True,
            },
        )

    def _artifact_descriptor(self, binding: dict[str, Any]) -> LayerDescriptor:
        artifact_metadata = dict(binding.get("metadata") or {})
        layer_type = "vector" if binding.get("layer_type") != "raster" else "raster"
        raster = None
        if layer_type == "raster":
            raster_payload = {
                "width": artifact_metadata.get("width"),
                "height": artifact_metadata.get("height"),
                "band_count": artifact_metadata.get("band_count", 1),
                "dtype": artifact_metadata.get("dtype", "float32"),
                "nodata": artifact_metadata.get("nodata"),
                "resolution_x": artifact_metadata.get("resolution_x"),
                "resolution_y": artifact_metadata.get("resolution_y"),
                "crs": binding.get("crs") or artifact_metadata.get("crs"),
                "transform": artifact_metadata.get("transform"),
                "bbox": artifact_metadata.get("bbox"),
            }
            try:
                raster = RasterMetadata.model_validate(raster_payload)
            except Exception:
                # A legacy artifact may not have raster metadata in its row;
                # the worker still loads it, while validation reports the
                # missing metadata instead of trusting client input.
                raster = None
        return LayerDescriptor(
            id=binding["layer_id"],
            project_id=binding["project_id"],
            name=binding["name"],
            layer_type=layer_type,
            geometry_type=binding.get("geometry_type"),
            crs=binding.get("crs"),
            format=binding.get("format"),
            storage_uri=binding.get("storage_uri"),
            bbox=artifact_metadata.get("bbox"),
            raster=raster,
            metadata={
                "storage_kind": "artifact",
                "artifact_id": binding.get("artifact_id"),
                "read_only": True,
            },
        )

    def _load_postgis(self, binding: dict[str, Any], project_id: str) -> Any:
        import geopandas as gpd

        schema, table = str(binding["schema"]), str(binding["table"])
        query = (
            f'SELECT * FROM "{schema}"."{table}" '
            "WHERE project_id = :project_id ORDER BY id"
        )
        with build_engine(self.stage4_database_url).connect() as connection:
            return gpd.read_postgis(
                text(query),
                connection,
                geom_col="geom",
                params={"project_id": project_id},
                crs=str(binding.get("crs") or "EPSG:4326"),
            )

    def _load_raster(self, binding: dict[str, Any]) -> Any:
        try:
            import rasterio
        except ImportError as exc:  # pragma: no cover - runtime dependency probe.
            raise RuntimeError("Rasterio is required to load a governed raster layer") from exc
        path = self._asset_path(str(binding["asset_id"]), binding.get("filename"))
        with rasterio.open(path) as dataset:
            from app.workflow.raster_tools import RasterData

            return RasterData(dataset.read(), dataset.profile.copy())

    def _load_artifact(self, binding: dict[str, Any]) -> Any:
        root = (
            Path(self.settings.workflow_artifact_root)
            if self.settings.workflow_artifact_root
            else None
        )
        if root is None:
            raise ValueError("workflow artifact storage is not configured")
        from app.workflow.artifacts import ArtifactStore

        path = ArtifactStore(root).path_for_external(str(binding["artifact_id"]))
        if str(binding.get("layer_type", "")).lower() == "raster":
            try:
                import rasterio
            except ImportError as exc:  # pragma: no cover - runtime dependency probe.
                raise RuntimeError(
                    "Rasterio is required to load a workflow raster artifact"
                ) from exc
            with rasterio.open(path) as dataset:
                from app.workflow.raster_tools import RasterData

                return RasterData(dataset.read(), dataset.profile.copy())
        import geopandas as gpd

        frame = gpd.read_file(path)
        return frame

    def _asset_path(self, asset_id: str, filename: Any) -> Path:
        storage = DataAssetStorage(self.asset_root)
        return storage.path_for_asset(asset_id, str(filename) if filename else None)
