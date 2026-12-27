import json
from datetime import UTC, datetime

import geopandas as gpd
from shapely.geometry import Point

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import ExecutableNode
from app.workflow.runtime import ExecutionContext
from app.workflow.schemas import NodePosition, WorkflowNode
from app.workflow.vector_tools import GeoPandasToolAdapter


def test_vector_artifact_serializes_datetime_attributes(tmp_path) -> None:
    frame = gpd.GeoDataFrame(
        [
            {
                "id": "hazard-1",
                "source_update_time": datetime(2026, 8, 25, tzinfo=UTC),
                "geometry": Point(0, 0),
            }
        ],
        crs="EPSG:4326",
    )
    node = ExecutableNode(
        node=WorkflowNode(id="source", tool_name="vector.reproject", position=NodePosition()),
        dependencies=(),
        bindings=(),
        resource_class="cpu_light",
        handler="vector_tools.reproject",
    )
    context = ExecutionContext(
        "run-datetime",
        "project_test",
        artifact_store=ArtifactStore(tmp_path),
        workflow_id="workflow-test",
    )
    result = GeoPandasToolAdapter()._store_frame(frame, node, context)
    artifact_path = context.artifact_store.path_for(
        result.outputs["output"].id, project_id="project_test"
    )
    document = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert (
        document["features"][0]["properties"]["source_update_time"] == "2026-08-25T00:00:00+00:00"
    )
