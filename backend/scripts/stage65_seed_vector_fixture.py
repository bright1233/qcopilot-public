"""Create a real managed vector input for the Stage 6.5 Celery E2E."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import uuid4

import geopandas as gpd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence
from app.workflow.schemas import WorkflowDefinition, WorkflowNode

if settings.workflow_persistence.lower() != "postgres":
    raise RuntimeError("QCOPILOT_WORKFLOW_PERSISTENCE must be postgres")

repository = WorkflowPersistence(settings.database_url)
repository.check_connection()
suffix = uuid4().hex[:12]
workflow = WorkflowDefinition(
    workflow_id=f"stage65_fixture_{suffix}",
    project_id="project_001",
    name="Stage 6.5 vector fixture",
    nodes=[WorkflowNode(id="fixture", tool_name="vector.fix_geometries")],
)
run_id = f"stage65_fixture_run_{suffix}"
repository.save_definition(workflow)
repository.create_run(run_id, workflow, project_id=workflow.project_id)
node_run_id = repository.save_node_run(
    run_id,
    "fixture",
    "vector.fix_geometries",
    status="completed",
    worker_name="stage65-fixture",
)
frame = gpd.GeoDataFrame(
    {"fault_id": [1, 2]},
    geometry=[LineString([(0, 0), (100, 0)]), LineString([(0, 50), (100, 50)])],
    crs="EPSG:3857",
)
root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
store = ArtifactStore(root)
stored = store.put_bytes(
    frame.to_json().encode(),
    project_id=workflow.project_id,
    workflow_run_id=run_id,
    node_run_id="fixture",
    artifact_type="vector",
    file_format="geojson",
    metadata={"feature_count": len(frame), "crs": "EPSG:3857"},
    temporary=False,
    provenance={"workflow_id": workflow.workflow_id, "tool_name": "fixture"},
)
repository.save_artifact(
    {
        "id": stored.ref.id,
        "project_id": workflow.project_id,
        "workflow_run_id": run_id,
        "node_run_id": node_run_id,
        "artifact_type": "vector",
        "format": stored.ref.format,
        "storage_uri": stored.ref.storage_uri,
        "crs": "EPSG:3857",
        "geometry_type": "LineString",
        "bbox_json": frame.total_bounds.tolist(),
        "size_bytes": stored.ref.metadata["size_bytes"],
        "checksum": stored.ref.metadata["checksum"],
        "metadata_json": {**stored.ref.metadata, "feature_count": len(frame)},
        "temporary": False,
        "created_at": stored.created_at,
    }
)
print(json.dumps({"artifact_id": stored.ref.id, "fixture_run_id": run_id}, ensure_ascii=False))
