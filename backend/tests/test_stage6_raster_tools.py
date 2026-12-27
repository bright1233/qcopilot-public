import asyncio

import geopandas as gpd
import numpy as np
import pytest
from rasterio.transform import from_origin
from shapely.geometry import Point, box

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import WorkflowCompiler
from app.workflow.raster_tools import RasterCatalog, RasterData, build_raster_handler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.runtime import ExecutionContext, LocalWorkflowExecutor
from app.workflow.schemas import LayerDescriptor, WorkflowDefinition, WorkflowNode
from app.workflow.validators import ValidationContext
from app.workflow.vector_tools import GISExecutionError


def _raster() -> RasterData:
    return RasterData(
        np.arange(25, dtype=np.float32).reshape(1, 5, 5),
        {
            "driver": "GTiff",
            "height": 5,
            "width": 5,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:3857",
            "transform": from_origin(0, 5, 1, 1),
            "nodata": -9999.0,
        },
    )


def _run(tool: str, params: dict, input_name: str = "input"):
    workflow = WorkflowDefinition(
        workflow_id="wf_raster",
        project_id="project_001",
        name=tool,
        nodes=[
            WorkflowNode(
                id="node", tool_name=tool, inputs={input_name: {"layer_id": "dem"}}, params=params
            )
        ],
        outputs=[
            {
                "name": "result",
                "data_type": "AnyRaster",
                "source_node_id": "node",
                "source_port": "output",
            }
        ],
    )
    layer = LayerDescriptor(
        id="dem",
        project_id="project_001",
        layer_type="raster",
        geometry_type="DEM",
        crs="EPSG:3857",
        raster=_raster().metadata,
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"dem": layer})
    )
    store = ArtifactStore()
    catalog = RasterCatalog({"dem": _raster()})
    context = ExecutionContext(
        "run_raster", "project_001", artifact_store=store, data_catalog=catalog
    )
    result = asyncio.run(
        LocalWorkflowExecutor(build_raster_handler(store).run).execute(compiled, context)
    )
    return result, catalog


def test_raster_slope_creates_geotiff_artifact_with_metadata() -> None:
    result, catalog = _run("raster.slope", {}, input_name="dem")
    assert result.status == "completed"
    artifact = result.outputs["result"]
    assert artifact.artifact_type == "raster"
    assert catalog.get(artifact.id).metadata.band_count == 1


def test_raster_calculate_is_allowlisted() -> None:
    result, catalog = _run("raster.calculate", {"expression": "band1 * 2"})
    assert result.status == "completed"
    assert float(catalog.get(result.outputs["result"].id).array[0, 0, 0]) == 0


def test_hillshade_creates_bounded_raster() -> None:
    result, catalog = _run("raster.hillshade", {}, input_name="dem")
    assert result.status == "completed"
    output = catalog.get(result.outputs["result"].id)
    assert output.array.shape == (1, 5, 5)
    assert float(np.nanmin(output.array)) >= 0
    assert float(np.nanmax(output.array)) <= 255


def test_weighted_overlay_requires_aligned_inputs_and_preserves_nodata() -> None:
    source = _raster()
    second = RasterData(
        np.full((1, 5, 5), 10, dtype=np.float32),
        {**source.profile, "nodata": -9999.0},
    )
    workflow = WorkflowDefinition(
        workflow_id="wf_weighted",
        project_id="project_001",
        name="weighted",
        nodes=[
            WorkflowNode(
                id="node",
                tool_name="raster.weighted_overlay",
                inputs={
                    "raster_1": {"layer_id": "dem"},
                    "raster_2": {"layer_id": "factor"},
                },
                params={"weights": [0.25, 0.75]},
            )
        ],
        outputs=[
            {
                "name": "result",
                "data_type": "AnyRaster",
                "source_node_id": "node",
                "source_port": "output",
            }
        ],
    )
    descriptors = {
        key: LayerDescriptor(
            id=key,
            project_id="project_001",
            layer_type="raster",
            geometry_type="Raster",
            crs="EPSG:3857",
            raster=value.metadata,
        )
        for key, value in {"dem": source, "factor": second}.items()
    }
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers=descriptors)
    )
    store = ArtifactStore()
    catalog = RasterCatalog({"dem": source, "factor": second})
    context = ExecutionContext(
        "run_weighted", "project_001", artifact_store=store, data_catalog=catalog
    )
    result = asyncio.run(
        LocalWorkflowExecutor(build_raster_handler(store).run).execute(compiled, context)
    )
    assert result.status == "completed"
    output = catalog.get(result.outputs["result"].id)
    assert float(output.array[0, 0, 1]) == 7.75


def test_zonal_statistics_returns_vector_artifact_with_metrics() -> None:
    raster = _raster()
    zones = gpd.GeoDataFrame(
        {"zone": ["west", "east"]},
        geometry=[box(0, 0, 2.5, 5), box(2.5, 0, 5, 5)],
        crs="EPSG:3857",
    )
    workflow = WorkflowDefinition(
        workflow_id="wf_zonal",
        project_id="project_001",
        name="zonal",
        nodes=[
            WorkflowNode(
                id="node",
                tool_name="raster.zonal_statistics",
                inputs={"raster": {"layer_id": "dem"}, "zones": {"layer_id": "zones"}},
                params={"statistics": ["count", "mean"]},
            )
        ],
        outputs=[
            {
                "name": "result",
                "data_type": "AnyVector",
                "source_node_id": "node",
                "source_port": "output",
            }
        ],
    )
    descriptors = {
        "dem": LayerDescriptor(
            id="dem",
            project_id="project_001",
            layer_type="raster",
            geometry_type="DEM",
            crs="EPSG:3857",
            raster=raster.metadata,
        ),
        "zones": LayerDescriptor(
            id="zones",
            project_id="project_001",
            layer_type="vector",
            geometry_type="Polygon",
            crs="EPSG:3857",
        ),
    }
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers=descriptors)
    )
    store = ArtifactStore()

    class MixedCatalog:
        def __init__(self) -> None:
            self.values = {"dem": raster, "zones": zones}

        def get(self, key: str):
            return self.values[key]

        def put(self, key: str, value) -> None:
            self.values[key] = value

    catalog = MixedCatalog()
    context = ExecutionContext(
        "run_zonal", "project_001", artifact_store=store, data_catalog=catalog
    )
    result = asyncio.run(
        LocalWorkflowExecutor(build_raster_handler(store).run).execute(compiled, context)
    )
    assert result.status == "completed"
    artifact = result.outputs["result"]
    assert artifact.artifact_type == "vector"
    output = catalog.get(artifact.id)
    assert list(output["r_count"]) == [15, 10]
    assert output["r_mean"].notna().all()


def test_rasterize_proximity_and_idw_execute_on_projected_grid() -> None:
    source = _raster()
    source.array[0, 2, 2] = 1
    points = gpd.GeoDataFrame(
        {"grade": [10.0, 20.0]},
        geometry=[Point(0.5, 4.5), Point(4.5, 0.5)],
        crs="EPSG:3857",
    )
    catalog = RasterCatalog({"template": source, "input": source, "points": points})
    from app.workflow.raster_tools import RasterioToolAdapter

    adapter = RasterioToolAdapter(ArtifactStore())
    execution_context = ExecutionContext(
        "run_primitives", "project_001", artifact_store=ArtifactStore(), data_catalog=catalog
    )
    rasterized = adapter.rasterize_vector(
        {"vector": points, "template": source},
        {"value_field": "grade", "fill": -1},
        execution_context,
    )
    assert rasterized.array.shape == (1, 5, 5)
    assert float(rasterized.array[0, 0, 0]) == 10
    proximity = adapter.proximity(
        {"input": source}, {"target_values": [1]}, execution_context
    )
    assert float(proximity.array[0, 2, 2]) == 0
    assert float(proximity.array[0, 2, 3]) == 1
    interpolated = adapter.idw_interpolation(
        {"points": points, "template": source},
        {"value_field": "grade", "power": 2},
        execution_context,
    )
    assert interpolated.array.shape == (1, 5, 5)
    assert float(interpolated.array[0, 0, 0]) == 10


def test_weighted_overlay_can_enforce_normalized_factor_contract() -> None:
    source = _raster()
    adapter = build_raster_handler(ArtifactStore())
    context = ExecutionContext(
        "run_normalized",
        "project_001",
        artifact_store=ArtifactStore(),
        data_catalog=RasterCatalog(),
    )
    with pytest.raises(GISExecutionError, match="normalized"):
        adapter.weighted_overlay(
            {"raster_1": source, "raster_2": source},
            {"weights": [0.5, 0.5], "require_normalized": True},
            context,
        )
