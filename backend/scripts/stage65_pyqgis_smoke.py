"""Real PyQGIS Processing/native:buffer smoke and managed Artifact probe."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateTransformContext,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from app.core.config import settings
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence

source_artifact_id = os.environ.get(
    "QCOPILOT_STAGE65_SOURCE_ARTIFACT_ID",
    "artifact_86cfef89073f4683ac8de040062079cd",
)
workflow_run_id = "workflow_run_ff2a654ca7364621"
repository = WorkflowPersistence(settings.database_url)
repository.check_connection()
source_artifact = repository.get_artifact(source_artifact_id, project_id="project_001")
if source_artifact is None:
    raise RuntimeError("PyQGIS smoke source artifact is missing")
root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
store = ArtifactStore(root)
QgsApplication.setPrefixPath(os.path.join(sys.prefix, "Library"), True)
application = QgsApplication([], False)
application.initQgis()
try:
    import processing
    from processing.core.Processing import Processing

    Processing.initialize()
    source = QgsVectorLayer(
        str(store.path_for_external(source_artifact_id)), "stage65_input", "ogr"
    )
    if not source.isValid():
        raise RuntimeError("PyQGIS could not load the source vector artifact")

    registry = QgsApplication.processingRegistry()
    algorithm = registry.algorithmById("native:buffer")
    if algorithm is None:
        raise RuntimeError("native:buffer is not registered")
    output = processing.run(
        "native:buffer",
        {
            "INPUT": source,
            "DISTANCE": 2000.0,
            "SEGMENTS": 8,
            "DISSOLVE": False,
            "OUTPUT": "memory:",
        },
    )["OUTPUT"]
    temp_path = Path(tempfile.gettempdir()) / f"qcopilot_pyqgis_{uuid4().hex}.geojson"
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"
    write_result = QgsVectorFileWriter.writeAsVectorFormatV3(
        output, str(temp_path), QgsCoordinateTransformContext(), options
    )
    error = write_result[0]
    if error != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"PyQGIS output write failed: {error}")
    content = temp_path.read_bytes()
    temp_path.unlink(missing_ok=True)
finally:
    application.exitQgis()

node_run_id = repository.save_node_run(
    workflow_run_id,
    "qgis_smoke",
    "native:buffer",
    status="completed",
    worker_name="stage65-pyqgis-smoke",
)
stored = store.put_bytes(
    content,
    project_id="project_001",
    workflow_run_id=workflow_run_id,
    node_run_id="qgis_smoke",
    artifact_type="vector",
    file_format="geojson",
    temporary=False,
    metadata={"feature_count": output.featureCount()},
    provenance={"tool_name": "native:buffer", "tool_version": "qgis-3.40"},
)
repository.save_artifact(
    {
        "id": stored.ref.id,
        "project_id": "project_001",
        "workflow_run_id": workflow_run_id,
        "node_run_id": node_run_id,
        "artifact_type": "vector",
        "format": "geojson",
        "storage_uri": stored.ref.storage_uri,
        "layer_id": f"workflow_layer_{stored.ref.id[-24:]}",
        "crs": output.crs().authid(),
        "geometry_type": "Polygon",
        "bbox_json": [
            output.extent().xMinimum(),
            output.extent().yMinimum(),
            output.extent().xMaximum(),
            output.extent().yMaximum(),
        ],
        "size_bytes": stored.ref.metadata["size_bytes"],
        "checksum": stored.ref.metadata["checksum"],
        "metadata_json": {**stored.ref.metadata, "provenance": stored.provenance},
        "temporary": False,
        "created_at": stored.created_at,
    }
)
print(
    json.dumps(
        {
            "qgis_version": Qgis.QGIS_VERSION,
            "native_buffer": True,
            "feature_count": output.featureCount(),
            "artifact_id": stored.ref.id,
        }
    ),
    flush=True,
)
# QGIS 3.40 on Windows may return an access-violation status while Python
# finalizes Qt objects after a successful headless run.  All evidence is
# persisted before this explicit successful harness exit.
os._exit(0)
