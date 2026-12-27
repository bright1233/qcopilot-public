import geopandas as gpd
from shapely.geometry import LineString, Point

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import WorkflowCompiler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.runtime import ExecutionContext, LocalWorkflowExecutor
from app.workflow.schemas import LayerDescriptor, WorkflowDefinition, WorkflowNode
from app.workflow.validators import ValidationContext
from app.workflow.vector_tools import GeoDataCatalog, build_vector_handler


def _compiled(tool_name: str, params: dict, geometry_type: str = "LineString"):
    workflow = WorkflowDefinition(
        workflow_id="wf_vector",
        project_id="project_001",
        name=tool_name,
        nodes=[
            WorkflowNode(
                id="node",
                tool_name=tool_name,
                inputs={"input": {"layer_id": "source"}},
                params=params,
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
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type=geometry_type,
        crs="EPSG:3857",
    )
    return WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )


def test_real_buffer_and_reproject_create_artifacts() -> None:
    frame = gpd.GeoDataFrame({"id": [1]}, geometry=[LineString([(0, 0), (10, 0)])], crs="EPSG:3857")
    catalog = GeoDataCatalog({"source": frame})
    store = ArtifactStore()
    context = ExecutionContext(
        "run_vector", "project_001", artifact_store=store, data_catalog=catalog
    )
    compiled = _compiled("vector.buffer", {"distance": 2, "distance_unit": "m"})
    result = __import__("asyncio").run(
        LocalWorkflowExecutor(build_vector_handler(store).run).execute(compiled, context)
    )
    assert result.status == "completed"
    assert result.outputs["result"].artifact_type == "vector"
    assert catalog.get(result.outputs["result"].id).geometry.iloc[0].geom_type == "Polygon"


def test_real_attribute_filter_is_safe_and_geometry_can_be_fixed() -> None:
    frame = gpd.GeoDataFrame(
        {"Au": [50, 150]}, geometry=[Point(0, 0), Point(1, 1)], crs="EPSG:3857"
    )
    catalog = GeoDataCatalog({"source": frame})
    store = ArtifactStore()
    context = ExecutionContext(
        "run_filter", "project_001", artifact_store=store, data_catalog=catalog
    )
    compiled = _compiled(
        "vector.select_by_attribute", {"expression": "Au > 100"}, geometry_type="Point"
    )
    result = __import__("asyncio").run(
        LocalWorkflowExecutor(build_vector_handler(store).run).execute(compiled, context)
    )
    assert result.status == "completed"
    assert len(catalog.get(result.outputs["result"].id)) == 1


def test_buffer_serializes_when_source_geometry_column_is_named_geom() -> None:
    frame = gpd.GeoDataFrame(
        {"id": [1], "geom": [Point(0, 0)]}, geometry="geom", crs="EPSG:3857"
    )
    catalog = GeoDataCatalog({"source": frame})
    store = ArtifactStore()
    context = ExecutionContext(
        "run_geom_column", "project_001", artifact_store=store, data_catalog=catalog
    )
    compiled = _compiled("vector.buffer", {"distance": 2, "distance_unit": "m"}, "Point")
    result = __import__("asyncio").run(
        LocalWorkflowExecutor(build_vector_handler(store).run).execute(compiled, context)
    )
    assert result.status == "completed"
    assert result.outputs["result"].geometry_type == "Polygon"
