from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image

from app.reporting.domain import ReportTable, SourceRef
from app.reporting.figure_table_materializer import FigureArtifactMaterializer, TableMaterializer
from app.reporting.registries import RegisteredArtifact


def _image_artifact(path: Path, project_id: str = "project-1") -> RegisteredArtifact:
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    return RegisteredArtifact(
        artifact_id="map-1",
        artifact_type="map_export",
        format="png",
        storage_uri="artifact://map-1",
        managed_path=str(path),
        workflow_run_id="workflow-1",
        node_run_id="node-1",
        metadata={"checksum": checksum},
        provenance={"source_artifact_id": "workflow-map-1"},
        source_ref=SourceRef(
            source_type="map_export",
            source_id="map-1",
            permission_context=f"project:{project_id}",
        ),
    )


def _table() -> ReportTable:
    return ReportTable(
        report_version_id="version-1",
        table_key="hazard_inventory",
        title="隐患清单",
        columns=[
            {"name": "id", "type": "string"},
            {"name": "risk", "type": "string"},
        ],
        rows=[{"id": "H-1", "risk": "高"}],
        source_refs=[
            SourceRef(
                source_type="data_query",
                source_id="result-1",
                permission_context="project:project-1",
            )
        ],
        section_key="hazards",
    )


def test_figure_materializer_requires_real_checksum_and_readable_image(tmp_path: Path) -> None:
    path = tmp_path / "map.png"
    Image.new("RGB", (32, 24), "#9bc4d6").save(path)

    result = FigureArtifactMaterializer().materialize(
        [_image_artifact(path)], project_id="project-1"
    )

    assert result.status == "resolved"
    assert result.figures["map-1"].managed_path == str(path)


def test_figure_materializer_rejects_cross_project_and_checksum_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "map.png"
    Image.new("RGB", (32, 24), "#9bc4d6").save(path)
    artifact = _image_artifact(path, project_id="project-1").model_copy(
        update={"metadata": {"checksum": "wrong"}}
    )

    result = FigureArtifactMaterializer().materialize([artifact], project_id="project-2")

    assert result.status == "forbidden"
    assert any("permission" in error for error in result.errors)


def test_table_materializer_rejects_nested_raw_geojson_and_accepts_schema_rows() -> None:
    valid = TableMaterializer().materialize([_table()], project_id="project-1")
    invalid = TableMaterializer().materialize(
        [
            _table().model_copy(
                update={"rows": [{"id": "H-1", "risk": {"type": "Polygon"}}]}
            )
        ],
        project_id="project-1",
    )
    serialized_invalid = TableMaterializer().materialize(
        [
            _table().model_copy(
                update={
                    "rows": [
                        {
                            "id": "H-1",
                            "risk": '{"type":"Polygon","coordinates":[]}',
                        }
                    ]
                }
            )
        ],
        project_id="project-1",
    )

    assert valid.status == "resolved"
    assert valid.tables["hazard_inventory"].rows[0]["id"] == "H-1"
    assert invalid.status == "invalid"
    assert any("nested" in error for error in invalid.errors)
    assert serialized_invalid.status == "invalid"
    assert any("serialized" in error for error in serialized_invalid.errors)
