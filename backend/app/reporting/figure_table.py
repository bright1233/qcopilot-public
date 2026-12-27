"""Figure/Table registries and source-backed resolvers."""

from __future__ import annotations

from typing import Literal

from app.reporting.domain import DomainModel, ReportFigure, ReportTable
from app.reporting.registries import RegisteredArtifact

FigureSourceType = Literal[
    "workflow_artifact",
    "project_file",
    "generated_chart",
    "map_export",
    "uploaded_image",
]
TableSourceType = Literal[
    "data_query",
    "rag_evidence",
    "workflow_artifact",
    "project_metadata",
    "manual_user_input",
]


class RegistryRegistration(DomainModel):
    status: Literal["registered", "duplicate", "source_conflict", "invalid"]
    key: str
    message: str = ""


class FigureResolution(DomainModel):
    status: Literal["resolved", "missing", "waiting_dependency", "forbidden", "broken"]
    figure: ReportFigure | None = None
    image_artifact: RegisteredArtifact | None = None
    source_artifact: RegisteredArtifact | None = None
    message: str = ""


class TableResolution(DomainModel):
    status: Literal["resolved", "missing", "waiting_user", "source_conflict", "invalid"]
    table: ReportTable | None = None
    message: str = ""


class FigureRegistry:
    def __init__(self) -> None:
        self._figures: dict[str, ReportFigure] = {}

    def register(self, figure: ReportFigure) -> RegistryRegistration:
        existing = self._figures.get(figure.figure_key)
        if existing is not None:
            if existing.model_dump(mode="json") == figure.model_dump(mode="json"):
                return RegistryRegistration(status="duplicate", key=figure.figure_key)
            return RegistryRegistration(
                status="source_conflict",
                key=figure.figure_key,
                message="figure key maps to different source/provenance",
            )
        self._figures[figure.figure_key] = figure
        return RegistryRegistration(status="registered", key=figure.figure_key)

    def get(self, figure_key: str) -> ReportFigure | None:
        return self._figures.get(figure_key)

    def all(self) -> list[ReportFigure]:
        return list(self._figures.values())


class TableRegistry:
    def __init__(self) -> None:
        self._tables: dict[str, ReportTable] = {}

    def register(self, table: ReportTable) -> RegistryRegistration:
        existing = self._tables.get(table.table_key)
        if existing is not None:
            if existing.model_dump(mode="json") == table.model_dump(mode="json"):
                return RegistryRegistration(status="duplicate", key=table.table_key)
            return RegistryRegistration(
                status="source_conflict",
                key=table.table_key,
                message="table key maps to different source/rows",
            )
        self._tables[table.table_key] = table
        return RegistryRegistration(status="registered", key=table.table_key)

    def get(self, table_key: str) -> ReportTable | None:
        return self._tables.get(table_key)

    def all(self) -> list[ReportTable]:
        return list(self._tables.values())


class FigureResolver:
    """Resolve figure slots only from registered, project-authorized artifacts."""

    def resolve(
        self,
        figure: ReportFigure,
        *,
        artifacts: dict[str, RegisteredArtifact],
        project_id: str,
    ) -> FigureResolution:
        image_artifact = artifacts.get(figure.image_artifact_id)
        if image_artifact is None:
            return FigureResolution(
                status="waiting_dependency",
                figure=figure,
                message=f"image artifact is missing: {figure.image_artifact_id}",
            )
        if image_artifact.source_ref.permission_context != f"project:{project_id}":
            return FigureResolution(
                status="forbidden", figure=figure, message="figure artifact is not authorized"
            )
        if image_artifact.source_ref.source_type not in {
            "workflow_artifact",
            "generated_chart",
            "map_export",
            "uploaded_image",
            "project_file",
        }:
            return FigureResolution(
                status="broken", figure=figure, message="image artifact source type is invalid"
            )
        source_artifact = None
        if figure.source_type == "workflow_artifact":
            if not figure.source_artifact_id:
                return FigureResolution(
                    status="broken", figure=figure, message="workflow source artifact ID is missing"
                )
            source_artifact = artifacts.get(figure.source_artifact_id)
            if source_artifact is None:
                return FigureResolution(
                    status="waiting_dependency",
                    figure=figure,
                    message="workflow source artifact is missing",
                )
            if source_artifact.source_ref.source_type != "workflow_artifact":
                return FigureResolution(
                    status="broken",
                    figure=figure,
                    message="figure source is not a Workflow Artifact",
                )
        if figure.source_type == "project_file" and not figure.source_file_id:
            return FigureResolution(
                status="broken", figure=figure, message="project file source ID is missing"
            )
        return FigureResolution(
            status="resolved",
            figure=figure,
            image_artifact=image_artifact,
            source_artifact=source_artifact,
        )


class TableResolver:
    """Resolve already-materialized table rows; never fill rows from a model."""

    _ALLOWED_SOURCE_TYPES = {
        "data_query",
        "rag_evidence",
        "workflow_artifact",
        "project_metadata",
        "manual_user_input",
    }

    def resolve(self, table: ReportTable, *, project_id: str) -> TableResolution:
        if not table.source_refs:
            return TableResolution(status="waiting_user", message="table requires a SourceRef")
        if any(
            source_ref.source_type not in self._ALLOWED_SOURCE_TYPES
            for source_ref in table.source_refs
        ):
            return TableResolution(
                status="invalid", table=table, message="table source type is not allowed"
            )
        if any(
            source_ref.permission_context
            and source_ref.permission_context != f"project:{project_id}"
            for source_ref in table.source_refs
        ):
            return TableResolution(
                status="source_conflict", table=table, message="table source is not authorized"
            )
        return TableResolution(status="resolved", table=table)
