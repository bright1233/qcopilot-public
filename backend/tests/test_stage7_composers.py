from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin

from app.reporting.composers import ChartComposer, ChartRequest, MapFigureComposer, MapFigureRequest
from app.reporting.domain import SourceRef
from app.reporting.registries import RegisteredArtifact
from app.reporting.validators import ArtifactProvenanceValidator
from app.workflow.artifacts import ArtifactStore


def _workflow_artifact(path: Path) -> RegisteredArtifact:
    return RegisteredArtifact(
        artifact_id="source-map",
        artifact_type="map",
        format="png",
        storage_uri="artifact://source-map",
        managed_path=str(path),
        workflow_run_id="workflow-1",
        node_run_id="node-1",
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="source-map",
            permission_context="project:project-1",
        ),
    )


def test_chart_composer_creates_real_source_backed_png_artifact(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    result = ChartComposer(store).compose(
        ChartRequest(
            chart_key="risk-trend",
            title="风险趋势",
            chart_type="line",
            project_id="project-1",
            report_run_id="report-run-1",
            x_field="month",
            y_field="risk",
            rows=[{"month": "1月", "risk": 0.2}, {"month": "2月", "risk": 0.3}],
            source_ref=SourceRef(source_type="data_query", source_id="result-1"),
        )
    )

    assert result.status == "resolved"
    assert result.artifact is not None
    assert result.artifact.source_ref.source_type == "generated_chart"
    assert result.artifact.managed_path is not None
    assert Path(result.artifact.managed_path).is_file()
    validation = ArtifactProvenanceValidator().validate([result.artifact], project_id="project-1")
    assert validation.valid is True


def test_chart_composer_does_not_fill_missing_rows() -> None:
    store = ArtifactStore()
    result = ChartComposer(store).compose(
        ChartRequest(
            chart_key="empty-chart",
            project_id="project-1",
            report_run_id="report-run-1",
            x_field="month",
            y_field="risk",
            rows=[{"month": "1月"}],
            source_ref=SourceRef(source_type="data_query", source_id="result-1"),
        )
    )

    assert result.status == "missing"
    assert result.artifact is None


def test_map_figure_composer_annotates_existing_workflow_image_without_running_gis(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "workflow-map.png"
    Image.new("RGB", (120, 80), "#9bc4d6").save(source_path)
    source = _workflow_artifact(source_path)
    store = ArtifactStore(tmp_path / "report-artifacts")

    result = MapFigureComposer(store).compose(
        MapFigureRequest(
            figure_key="slope-map",
            title="边坡分析图",
            project_id="project-1",
            report_run_id="report-run-1",
            source_artifact=source,
            show_north_arrow=True,
        )
    )

    assert result.status == "resolved"
    assert result.artifact is not None
    assert result.artifact.source_ref.source_type == "map_export"
    with Image.open(result.artifact.managed_path) as output:
        assert output.size == (120, 144)
    assert result.artifact.provenance["source_artifact_id"] == "source-map"


def test_map_figure_composer_renders_real_raster_and_geojson_overlay(tmp_path: Path) -> None:
    raster_path = tmp_path / "workflow-slope.tif"
    profile = {
        "driver": "GTiff",
        "height": 8,
        "width": 8,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:3857",
        "transform": from_origin(0, 800, 100, 100),
    }
    values = np.linspace(0.1, 1.0, 64, dtype=np.float32).reshape((8, 8))
    with rasterio.open(raster_path, "w", **profile) as dataset:
        dataset.write(values, 1)

    vector_path = tmp_path / "workflow-boundary.geojson"
    vector_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"id": "B-1"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[100, 100], [300, 100], [300, 300], [100, 100]]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    source = RegisteredArtifact(
        artifact_id="source-raster",
        artifact_type="raster",
        format="tif",
        storage_uri="artifact://source-raster",
        managed_path=str(raster_path),
        workflow_run_id="workflow-1",
        node_run_id="raster-1",
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="source-raster",
            permission_context="project:project-1",
        ),
    )
    overlay = RegisteredArtifact(
        artifact_id="source-vector",
        artifact_type="vector",
        format="geojson",
        storage_uri="artifact://source-vector",
        managed_path=str(vector_path),
        workflow_run_id="workflow-1",
        node_run_id="vector-1",
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="source-vector",
            permission_context="project:project-1",
        ),
    )

    result = MapFigureComposer(ArtifactStore(tmp_path / "report-artifacts")).compose(
        MapFigureRequest(
            figure_key="slope-map",
            title="坡度图",
            project_id="project-1",
            report_run_id="report-run-1",
            source_artifact=source,
            overlay_artifacts=[overlay],
            show_north_arrow=True,
        )
    )

    assert result.status == "resolved"
    assert result.artifact is not None
    with Image.open(result.artifact.managed_path) as output:
        pixels = np.asarray(output.convert("RGB"))
        assert output.width > 300
        assert output.height > 200
        assert float(pixels.mean()) > 10
        assert int(pixels.max()) - int(pixels.min()) > 30
    assert result.artifact.provenance["overlay_artifact_ids"] == ["source-vector"]
