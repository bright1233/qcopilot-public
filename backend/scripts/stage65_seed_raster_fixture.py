"""Create a real managed DEM GeoTIFF input for the Stage 6.5 Celery E2E."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import uuid4

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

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
    workflow_id=f"stage65_dem_fixture_{suffix}",
    project_id="project_001",
    name="Stage 6.5 DEM fixture",
    nodes=[WorkflowNode(id="fixture", tool_name="raster.slope")],
)
run_id = f"stage65_dem_fixture_run_{suffix}"
repository.save_definition(workflow)
repository.create_run(run_id, workflow, project_id=workflow.project_id)
node_run_id = repository.save_node_run(
    run_id,
    "fixture",
    "raster.slope",
    status="completed",
    worker_name="stage65-fixture",
)
array = np.arange(400, dtype=np.float32).reshape((1, 20, 20))
profile = {
    "driver": "GTiff",
    "height": 20,
    "width": 20,
    "count": 1,
    "dtype": "float32",
    "crs": "EPSG:3857",
    "transform": from_origin(0, 200, 10, 10),
    "nodata": -9999.0,
}
with MemoryFile() as memory:
    with memory.open(**profile) as dataset:
        dataset.write(array)
    content = memory.read()
root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
store = ArtifactStore(root)
stored = store.put_bytes(
    content,
    project_id=workflow.project_id,
    workflow_run_id=run_id,
    node_run_id="fixture",
    artifact_type="raster",
    file_format="tif",
    metadata={
        "width": 20,
        "height": 20,
        "band_count": 1,
        "dtype": "float32",
        "nodata": -9999.0,
        "crs": "EPSG:3857",
        "resolution_x": 10.0,
        "resolution_y": 10.0,
    },
    temporary=False,
    provenance={"workflow_id": workflow.workflow_id, "tool_name": "fixture"},
)
repository.save_artifact(
    {
        "id": stored.ref.id,
        "project_id": workflow.project_id,
        "workflow_run_id": run_id,
        "node_run_id": node_run_id,
        "artifact_type": "raster",
        "format": stored.ref.format,
        "storage_uri": stored.ref.storage_uri,
        "crs": "EPSG:3857",
        "size_bytes": stored.ref.metadata["size_bytes"],
        "checksum": stored.ref.metadata["checksum"],
        "metadata_json": {**stored.ref.metadata, "width": 20, "height": 20},
        "temporary": False,
        "created_at": stored.created_at,
    }
)
print(json.dumps({"artifact_id": stored.ref.id, "fixture_run_id": run_id}, ensure_ascii=False))
