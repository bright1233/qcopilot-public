"""Real GDAL Python smoke and managed Artifact probe."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence
from app.workflow.schemas import WorkflowDefinition, WorkflowNode

if settings.workflow_persistence.lower() != "postgres":
    raise RuntimeError("QCOPILOT_WORKFLOW_PERSISTENCE must be postgres")
if ogr.GetDriverByName("GeoJSON") is None:
    raise RuntimeError("OGR GeoJSON driver is unavailable")

repository = WorkflowPersistence(settings.database_url)
repository.check_connection()
suffix = uuid4().hex[:12]
workflow = WorkflowDefinition(
    workflow_id=f"stage65_gdal_{suffix}",
    project_id="project_001",
    name="Stage 6.5 GDAL smoke",
    nodes=[WorkflowNode(id="translate", tool_name="gdal.translate")],
)
run_id = f"stage65_gdal_run_{suffix}"
repository.save_definition(workflow)
repository.create_run(run_id, workflow, project_id=workflow.project_id)
node_run_id = repository.save_node_run(
    run_id,
    "translate",
    "gdal.translate",
    status="running",
    worker_name="stage65-gdal",
)
input_uri = "/vsimem/stage65-input.tif"
output_uri = "/vsimem/stage65-output.tif"
driver = gdal.GetDriverByName("GTiff")
dataset = driver.Create(input_uri, 8, 8, 1, gdal.GDT_Float32)
dataset.SetGeoTransform((0, 10, 0, 80, 0, -10))
spatial_ref = osr.SpatialReference()
spatial_ref.ImportFromEPSG(3857)
dataset.SetProjection(spatial_ref.ExportToWkt())
dataset.GetRasterBand(1).WriteArray(np.arange(64, dtype=np.float32).reshape((8, 8)))
dataset.FlushCache()
dataset = None
translated = gdal.Translate(output_uri, input_uri, format="GTiff")
translated.FlushCache()
translated = None
content = gdal.VSIGetMemFileBuffer_unsafe(output_uri)
if not content:
    raise RuntimeError("GDAL Translate produced no bytes")
gdal.Unlink(input_uri)
gdal.Unlink(output_uri)
root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
store = ArtifactStore(root)
stored = store.put_bytes(
    bytes(content),
    project_id=workflow.project_id,
    workflow_run_id=run_id,
    node_run_id="translate",
    artifact_type="raster",
    file_format="tif",
    temporary=False,
    provenance={
        "workflow_id": workflow.workflow_id,
        "tool_name": "gdal.translate",
        "tool_version": gdal.VersionInfo("--version"),
    },
)
repository.save_artifact(
    {
        "id": stored.ref.id,
        "project_id": workflow.project_id,
        "workflow_run_id": run_id,
        "node_run_id": node_run_id,
        "artifact_type": "raster",
        "format": "tif",
        "storage_uri": stored.ref.storage_uri,
        "crs": "EPSG:3857",
        "size_bytes": stored.ref.metadata["size_bytes"],
        "checksum": stored.ref.metadata["checksum"],
        "metadata_json": {"gdal_version": gdal.VersionInfo("--version")},
        "temporary": False,
        "created_at": stored.created_at,
    }
)
repository.save_node_run(
    run_id,
    "translate",
    "gdal.translate",
    status="completed",
    output_json={"artifact_id": stored.ref.id},
    artifact_ids=[stored.ref.id],
)
repository.update_run(
    run_id,
    status="completed",
    output_artifacts_json={"result": stored.ref.model_dump()},
)
print(
    json.dumps(
        {
            "gdal_version": gdal.VersionInfo("--version"),
            "artifact_id": stored.ref.id,
            "size_bytes": len(content),
        }
    )
)
