from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.reporting.domain import ReportFigure, ReportTable, SourceRef
from app.reporting.figure_table import FigureRegistry, FigureResolver, TableRegistry, TableResolver
from app.reporting.registries import RegisteredArtifact


def _artifact(artifact_id: str, source_type: str = "workflow_artifact") -> RegisteredArtifact:
    return RegisteredArtifact(
        artifact_id=artifact_id,
        artifact_type="map",
        format="png",
        storage_uri=f"artifact://{artifact_id}",
        workflow_run_id="run-1" if source_type == "workflow_artifact" else None,
        node_run_id="node-1" if source_type == "workflow_artifact" else None,
        source_ref=SourceRef(
            source_type=source_type,
            source_id=artifact_id,
            permission_context="project:project-1",
        ),
    )


def test_figure_model_and_resolver_require_real_image_and_workflow_artifacts() -> None:
    with pytest.raises(ValidationError):
        ReportFigure(
            report_version_id="version-1",
            figure_key="slope_map",
            source_type="workflow_artifact",
            image_artifact_id="image-1",
            section_key="gis_analysis",
        )
    figure = ReportFigure(
        report_version_id="version-1",
        figure_key="slope_map",
        source_type="workflow_artifact",
        source_artifact_id="artifact-1",
        image_artifact_id="image-1",
        section_key="gis_analysis",
    )
    resolved = FigureResolver().resolve(
        figure,
        artifacts={"artifact-1": _artifact("artifact-1"), "image-1": _artifact("image-1")},
        project_id="project-1",
    )
    missing = FigureResolver().resolve(
        figure,
        artifacts={"image-1": _artifact("image-1")},
        project_id="project-1",
    )

    assert resolved.status == "resolved"
    assert resolved.source_artifact is not None
    assert missing.status == "waiting_dependency"


def test_figure_registry_rejects_same_key_with_different_source() -> None:
    first = ReportFigure(
        report_version_id="version-1",
        figure_key="map",
        source_type="workflow_artifact",
        source_artifact_id="artifact-1",
        image_artifact_id="image-1",
        section_key="overview",
    )
    second = first.model_copy(update={"source_artifact_id": "artifact-2"})
    registry = FigureRegistry()

    assert registry.register(first).status == "registered"
    assert registry.register(first).status == "duplicate"
    assert registry.register(second).status == "source_conflict"


def test_table_model_and_resolver_require_source_refs() -> None:
    with pytest.raises(ValidationError):
        ReportTable(
            report_version_id="version-1",
            table_key="faults",
            section_key="overview",
        )
    source = SourceRef(
        source_type="data_query",
        source_id="result-1",
        permission_context="project:project-1",
    )
    table = ReportTable(
        report_version_id="version-1",
        table_key="faults",
        title="断层统计",
        columns=[{"name": "count"}],
        rows=[{"count": 15}],
        source_refs=[source],
        section_key="overview",
    )
    registry = TableRegistry()

    assert registry.register(table).status == "registered"
    assert TableResolver().resolve(table, project_id="project-1").status == "resolved"
    assert TableResolver().resolve(table, project_id="foreign").status == "source_conflict"
