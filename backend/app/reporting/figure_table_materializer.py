"""Fail-closed materialization checks for report figures and tables."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import Field

from app.reporting.domain import DomainModel, ReportTable
from app.reporting.figure_table import TableResolver
from app.reporting.registries import RegisteredArtifact

FigureMaterializationStatus = Literal["resolved", "waiting_dependency", "forbidden", "broken"]
TableMaterializationStatus = Literal["resolved", "waiting_source", "source_conflict", "invalid"]


class FigureMaterializationResult(DomainModel):
    status: FigureMaterializationStatus
    figures: dict[str, RegisteredArtifact] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class TableMaterializationResult(DomainModel):
    status: TableMaterializationStatus
    tables: dict[str, ReportTable] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class FigureArtifactMaterializer:
    """Accept only real, readable, checksum-verified image artifacts."""

    _IMAGE_FORMATS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff"}
    _SOURCE_TYPES = {
        "workflow_artifact",
        "generated_chart",
        "map_export",
        "uploaded_image",
        "project_file",
    }

    def materialize(
        self,
        artifacts: Iterable[RegisteredArtifact],
        *,
        project_id: str,
    ) -> FigureMaterializationResult:
        figures: dict[str, RegisteredArtifact] = {}
        errors: list[str] = []
        status: FigureMaterializationStatus = "resolved"
        for artifact in artifacts:
            item_errors = self._validate(artifact, project_id)
            if item_errors:
                errors.extend(f"{artifact.artifact_id}: {error}" for error in item_errors)
                if any("permission" in error for error in item_errors):
                    status = "forbidden"
                elif any("missing" in error for error in item_errors):
                    status = "waiting_dependency"
                else:
                    status = "broken"
            else:
                figures[artifact.artifact_id] = artifact
        return FigureMaterializationResult(status=status, figures=figures, errors=errors)

    def _validate(self, artifact: RegisteredArtifact, project_id: str) -> list[str]:
        errors: list[str] = []
        if artifact.source_ref.source_type not in self._SOURCE_TYPES:
            errors.append("figure source type is not renderable")
        if artifact.source_ref.permission_context != f"project:{project_id}":
            errors.append("figure permission context does not authorize this project")
        if not artifact.managed_path:
            errors.append("managed image path is missing")
            return errors
        path = Path(artifact.managed_path)
        if not path.is_file():
            errors.append("managed image file is missing")
            return errors
        if artifact.format.lower().lstrip(".") not in self._IMAGE_FORMATS:
            errors.append(f"unsupported image format: {artifact.format}")
        expected_checksum = str(artifact.metadata.get("checksum") or "").strip()
        if not expected_checksum:
            errors.append("image checksum is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected_checksum:
            errors.append("image checksum mismatch")
        try:
            from PIL import Image

            with Image.open(path) as image:
                image.verify()
        except (OSError, ValueError) as exc:
            errors.append(f"image cannot be decoded: {exc}")
        if artifact.source_ref.source_type == "workflow_artifact":
            if not artifact.workflow_run_id or not artifact.node_run_id:
                errors.append("workflow figure provenance is incomplete")
            if artifact.storage_uri != f"artifact://{artifact.artifact_id}":
                errors.append("workflow figure storage URI is not managed")
        if artifact.source_ref.source_type == "map_export" and not artifact.provenance.get(
            "source_artifact_id"
        ):
            errors.append("map export source Workflow Artifact is missing")
        return errors


class TableMaterializer:
    """Validate structured rows before they reach the DOCX table writer."""

    def materialize(
        self,
        tables: Iterable[ReportTable],
        *,
        project_id: str,
    ) -> TableMaterializationResult:
        result: dict[str, ReportTable] = {}
        errors: list[str] = []
        status: TableMaterializationStatus = "resolved"
        for table in tables:
            item_errors = self._validate(table, project_id)
            if item_errors:
                errors.extend(f"{table.table_key}: {error}" for error in item_errors)
                if any("authorized" in error for error in item_errors):
                    status = "source_conflict"
                elif any("required" in error or "missing" in error for error in item_errors):
                    status = "waiting_source"
                else:
                    status = "invalid"
            else:
                result[table.table_key] = table
        return TableMaterializationResult(status=status, tables=result, errors=errors)

    @staticmethod
    def _validate(table: ReportTable, project_id: str) -> list[str]:
        errors: list[str] = []
        resolution = TableResolver().resolve(table, project_id=project_id)
        if resolution.status != "resolved":
            errors.append(resolution.message or "table source is not resolved")
        names: list[str] = []
        for column in table.columns:
            name = str(column.get("name") or column.get("key") or "").strip()
            if not name:
                errors.append("table column name is required")
            if name in names:
                errors.append(f"duplicate table column: {name}")
            names.append(name)
        if not names:
            errors.append("table requires a column schema")
        for row in table.rows:
            missing = [name for name in names if name not in row]
            if missing:
                errors.append(f"table row is missing columns: {missing}")
            for name, value in row.items():
                if isinstance(value, (dict, list, tuple, set)):
                    errors.append(f"table cell contains nested spatial/raw data: {name}")
                elif TableMaterializer._looks_like_raw_geojson(value):
                    errors.append(f"table cell contains serialized spatial/raw data: {name}")
        return errors

    @staticmethod
    def _looks_like_raw_geojson(value: object) -> bool:
        if not isinstance(value, str):
            return False
        text = value.strip()
        if not text.startswith("{"):
            return False
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return False
        if not isinstance(parsed, dict):
            return False
        geometry_types = {
            "Point",
            "MultiPoint",
            "LineString",
            "MultiLineString",
            "Polygon",
            "MultiPolygon",
            "GeometryCollection",
            "Feature",
            "FeatureCollection",
        }
        return parsed.get("type") in geometry_types or "coordinates" in parsed
