from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.platform.jobs.celery_app import celery_app
from app.workflow.artifacts import ArtifactStore

_qgis_application: Any = None


class _QgisPersistence:
    """Small SQL-only persistence bridge for the isolated QGIS worker.

    The main application models use modern SQLAlchemy mapped annotations.
    Importing those ORM models from an independently versioned PyQGIS worker
    can make SQLAlchemy evaluate incompatible annotations before the task can
    start. The worker only needs three narrow persistence operations, so keep
    this adapter on SQLAlchemy Core and avoid importing the ORM model module in
    the QGIS process.
    """

    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, pool_pre_ping=True)

    def check_connection(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def get_artifact(self, artifact_id: str, *, project_id: str) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT id, project_id, workflow_run_id, node_run_id, artifact_type, format, storage_uri
            FROM workflow_artifacts
            WHERE id = :artifact_id AND project_id = :project_id
            """
        )
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    statement, {"artifact_id": artifact_id, "project_id": project_id}
                )
                .mappings()
                .first()
            )
        return dict(row) if row else None

    def save_node_run(
        self,
        workflow_run_id: str,
        node_id: str,
        tool_name: str,
        **changes: Any,
    ) -> str:
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            existing = connection.execute(
                text(
                    "SELECT id FROM workflow_node_runs "
                    "WHERE workflow_run_id = :workflow_run_id AND node_id = :node_id"
                ),
                {"workflow_run_id": workflow_run_id, "node_id": node_id},
            ).scalar_one_or_none()
            node_run_id = str(existing or f"workflow_node_run_{uuid4().hex[:16]}")
            if existing is None:
                connection.execute(
                    text(
                        """
                        INSERT INTO workflow_node_runs
                        (id, workflow_run_id, node_id, tool_name, tool_version, status,
                         progress, input_json, params_json, output_json, artifact_ids,
                         worker_task_id, worker_name, attempt)
                        VALUES (:id, :workflow_run_id, :node_id, :tool_name, :tool_version,
                                :status, :progress, CAST(:input_json AS json),
                                CAST(:params_json AS json), CAST(:output_json AS json),
                                CAST(:artifact_ids AS json), :worker_task_id, :worker_name,
                                :attempt)
                        """
                    ),
                    {
                        "id": node_run_id,
                        "workflow_run_id": workflow_run_id,
                        "node_id": node_id,
                        "tool_name": tool_name,
                        "tool_version": changes.get("tool_version", "v1"),
                        "status": changes.get("status", "pending"),
                        "progress": changes.get("progress", 0),
                        "input_json": json.dumps(changes.get("input_json", {})),
                        "params_json": json.dumps(changes.get("params_json", {})),
                        "output_json": json.dumps(changes.get("output_json", {})),
                        "artifact_ids": json.dumps(changes.get("artifact_ids", [])),
                        "worker_task_id": changes.get("worker_task_id"),
                        "worker_name": changes.get("worker_name"),
                        "attempt": changes.get("attempt", 1),
                    },
                )
            else:
                update = {
                    "status": changes.get("status"),
                    "progress": changes.get("progress"),
                    "output_json": json.dumps(changes.get("output_json", {})),
                    "artifact_ids": json.dumps(changes.get("artifact_ids", [])),
                    "worker_task_id": changes.get("worker_task_id"),
                    "worker_name": changes.get("worker_name"),
                    "completed_at": now if changes.get("status") == "completed" else None,
                    "error_message": changes.get("error_message"),
                    "id": node_run_id,
                }
                connection.execute(
                    text(
                        """
                        UPDATE workflow_node_runs
                        SET status = COALESCE(:status, status),
                            progress = COALESCE(:progress, progress),
                            output_json = CASE WHEN :status IS NULL THEN output_json
                                               ELSE CAST(:output_json AS json) END,
                            artifact_ids = CASE WHEN :status IS NULL THEN artifact_ids
                                                 ELSE CAST(:artifact_ids AS json) END,
                            worker_task_id = COALESCE(:worker_task_id, worker_task_id),
                            worker_name = COALESCE(:worker_name, worker_name),
                            completed_at = CASE WHEN :status = 'completed'
                                                THEN :completed_at ELSE completed_at END,
                            error_message = COALESCE(:error_message, error_message)
                        WHERE id = :id
                        """
                    ),
                    update,
                )
        return node_run_id

    def save_artifact(self, artifact: dict[str, Any]) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO workflow_artifacts
                    (id, project_id, workflow_run_id, node_run_id, artifact_type, format,
                     storage_uri, layer_id, crs, geometry_type, bbox_json, size_bytes,
                     checksum, metadata_json, temporary, created_at, expires_at)
                    VALUES (:id, :project_id, :workflow_run_id, :node_run_id, :artifact_type,
                            :format, :storage_uri, :layer_id, :crs, :geometry_type,
                            CAST(:bbox_json AS json), :size_bytes, :checksum,
                            CAST(:metadata_json AS json), :temporary, :created_at,
                            :expires_at)
                    ON CONFLICT (id) DO UPDATE SET
                      storage_uri = EXCLUDED.storage_uri,
                      layer_id = EXCLUDED.layer_id,
                      crs = EXCLUDED.crs,
                      geometry_type = EXCLUDED.geometry_type,
                      bbox_json = EXCLUDED.bbox_json,
                      size_bytes = EXCLUDED.size_bytes,
                      checksum = EXCLUDED.checksum,
                      metadata_json = EXCLUDED.metadata_json,
                      temporary = EXCLUDED.temporary,
                      expires_at = EXCLUDED.expires_at
                    """
                ),
                {
                    "id": artifact["id"],
                    "project_id": artifact["project_id"],
                    "workflow_run_id": artifact["workflow_run_id"],
                    "node_run_id": artifact["node_run_id"],
                    "artifact_type": artifact["artifact_type"],
                    "format": artifact["format"],
                    "storage_uri": artifact["storage_uri"],
                    "layer_id": artifact.get("layer_id"),
                    "crs": artifact.get("crs"),
                    "geometry_type": artifact.get("geometry_type"),
                    "size_bytes": artifact.get("size_bytes"),
                    "checksum": artifact.get("checksum"),
                    "temporary": artifact.get("temporary", False),
                    "created_at": artifact.get("created_at", datetime.now(UTC)),
                    "expires_at": artifact.get("expires_at"),
                    "bbox_json": json.dumps(artifact.get("bbox_json")),
                    "metadata_json": json.dumps(artifact.get("metadata_json", {})),
                },
            )


def _bootstrap_qgis() -> Any:
    global _qgis_application
    if _qgis_application is not None:
        return _qgis_application
    from qgis.core import QgsApplication

    # The worker uses the regular application Python plus the QGIS Python
    # modules. Prefer an explicit prefix only when it exists in this Linux
    # container; a Windows path can remain in a shared .env file and must not
    # shadow the native Linux installation.
    configured_prefix = os.getenv("QGIS_PREFIX_PATH")
    qgis_prefix = (
        configured_prefix
        if configured_prefix and Path(configured_prefix).exists()
        else "/usr"
    )
    for candidate in (
        Path(qgis_prefix) / "share" / "qgis" / "python",
        Path("/usr/share/qgis/python"),
        Path("/usr/share/qgis/python/plugins"),
    ):
        if candidate.exists() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    QgsApplication.setPrefixPath(qgis_prefix, True)
    _qgis_application = QgsApplication([], False)
    _qgis_application.initQgis()
    import processing  # noqa: F401
    from processing.core.Processing import Processing

    Processing.initialize()

    if QgsApplication.processingRegistry().algorithmById("native:buffer") is None:
        raise RuntimeError("QGIS native:buffer provider is unavailable")
    return _qgis_application


@celery_app.task(bind=True, name="qcopilot.workflow.qgis")
def qgis_native_buffer_task(
    task: Any,
    source_artifact_id: str,
    project_id: str,
    workflow_run_id: str,
    distance: float = 2000.0,
) -> dict[str, Any]:
    settings = get_settings()
    app = _bootstrap_qgis()
    del app
    import processing
    from qgis.core import Qgis, QgsCoordinateTransformContext, QgsVectorFileWriter, QgsVectorLayer

    repository = _QgisPersistence(settings.database_url)
    repository.check_connection()
    artifact = repository.get_artifact(source_artifact_id, project_id=project_id)
    if artifact is None:
        raise RuntimeError("source artifact is unavailable")
    root = Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
    store = ArtifactStore(root)
    source_path = store.path_for_external(source_artifact_id)
    source = QgsVectorLayer(str(source_path), "stage65_input", "ogr")
    if not source.isValid():
        raise RuntimeError("QGIS could not load the source vector artifact")
    output = processing.run(
        "native:buffer",
        {
            "INPUT": source,
            "DISTANCE": float(distance),
            "SEGMENTS": 8,
            "DISSOLVE": False,
            "OUTPUT": "memory:",
        },
    )["OUTPUT"]
    node_run_id = repository.save_node_run(
        workflow_run_id,
        "qgis_buffer",
        "qgis.native_buffer",
        status="running",
        worker_task_id=task.request.id,
        worker_name=socket.gethostname(),
    )
    temp_path = Path(tempfile.gettempdir()) / f"qcopilot_qgis_{uuid4().hex}.geojson"
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"
    write_result = QgsVectorFileWriter.writeAsVectorFormatV3(
        output, str(temp_path), QgsCoordinateTransformContext(), options
    )
    error = write_result[0]
    if error != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"QGIS failed to write native:buffer output: {error}")
    content = temp_path.read_bytes()
    temp_path.unlink(missing_ok=True)
    stored = store.put_bytes(
        content,
        project_id=project_id,
        workflow_run_id=workflow_run_id,
        node_run_id="qgis_buffer",
        artifact_type="vector",
        file_format="geojson",
        temporary=False,
        metadata={"feature_count": output.featureCount()},
        provenance={
            "tool_name": "native:buffer",
            "tool_version": f"qgis-{Qgis.QGIS_VERSION}",
            "workflow_run_id": workflow_run_id,
        },
    )
    repository.save_artifact(
        {
            "id": stored.ref.id,
            "project_id": project_id,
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
            "metadata_json": {
                **stored.ref.metadata,
                "provenance": stored.provenance,
            },
            "temporary": False,
            "created_at": stored.created_at,
        }
    )
    repository.save_node_run(
        workflow_run_id,
        "qgis_buffer",
        "qgis.native_buffer",
        status="completed",
        output_json={"artifact_id": stored.ref.id},
        artifact_ids=[stored.ref.id],
    )
    return {"artifact_id": stored.ref.id, "feature_count": output.featureCount()}


@celery_app.task(bind=True, name="qcopilot.workflow.qgis_contour")
def qgis_contour_task(
    task: Any,
    source_artifact_id: str,
    project_id: str,
    workflow_run_id: str,
    interval: float = 10.0,
) -> dict[str, Any]:
    """Execute the reviewed GDAL contour contract in the isolated QGIS worker."""

    settings = get_settings()
    if not 0 < float(interval) <= 1_000_000:
        raise ValueError("contour interval must be greater than 0 and at most 1000000")
    _bootstrap_qgis()
    import processing
    from qgis.core import Qgis, QgsCoordinateTransformContext, QgsVectorFileWriter, QgsVectorLayer

    repository = _QgisPersistence(settings.database_url)
    repository.check_connection()
    artifact = repository.get_artifact(source_artifact_id, project_id=project_id)
    if artifact is None or artifact.get("artifact_type") not in {None, "raster"}:
        raise RuntimeError("source raster artifact is unavailable")
    store = ArtifactStore(
        Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
    )
    source_path = store.path_for_external(source_artifact_id)
    node_run_id = repository.save_node_run(
        workflow_run_id,
        "qgis_contour",
        "qgis.gdal_contour",
        status="running",
        worker_task_id=task.request.id,
        worker_name=socket.gethostname(),
    )
    processing_result = processing.run(
        "gdal:contour",
        {
            "INPUT": str(source_path),
            "BAND": 1,
            "INTERVAL": float(interval),
            "FIELD_NAME": "ELEV",
            "CREATE_3D": False,
            "IGNORE_NODATA": False,
            "NODATA": None,
            "OFFSET": 0,
            "OUTPUT": "TEMPORARY_OUTPUT",
        },
    )
    output = QgsVectorLayer(str(processing_result["OUTPUT"]), "qcopilot_contours", "ogr")
    if not output.isValid():
        raise RuntimeError("QGIS could not load the contour output")
    temp_path = Path(tempfile.gettempdir()) / f"qcopilot_contour_{uuid4().hex}.geojson"
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"
    write_result = QgsVectorFileWriter.writeAsVectorFormatV3(
        output, str(temp_path), QgsCoordinateTransformContext(), options
    )
    if write_result[0] != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"QGIS failed to write contour output: {write_result[0]}")
    content = temp_path.read_bytes()
    temp_path.unlink(missing_ok=True)
    stored = store.put_bytes(
        content,
        project_id=project_id,
        workflow_run_id=workflow_run_id,
        node_run_id="qgis_contour",
        artifact_type="vector",
        file_format="geojson",
        temporary=False,
        metadata={"feature_count": output.featureCount(), "interval": float(interval)},
        provenance={
            "tool_name": "gdal:contour",
            "tool_version": f"qgis-{Qgis.QGIS_VERSION}",
            "workflow_run_id": workflow_run_id,
            "source_artifact_id": source_artifact_id,
        },
    )
    repository.save_artifact(
        {
            "id": stored.ref.id,
            "project_id": project_id,
            "workflow_run_id": workflow_run_id,
            "node_run_id": node_run_id,
            "artifact_type": "vector",
            "format": "geojson",
            "storage_uri": stored.ref.storage_uri,
            "layer_id": f"workflow_layer_{stored.ref.id[-24:]}",
            "crs": output.crs().authid(),
            "geometry_type": "LineString",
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
    repository.save_node_run(
        workflow_run_id,
        "qgis_contour",
        "qgis.gdal_contour",
        status="completed",
        output_json={"artifact_id": stored.ref.id},
        artifact_ids=[stored.ref.id],
    )
    return {
        "artifact_id": stored.ref.id,
        "feature_count": output.featureCount(),
        "interval": float(interval),
    }


@celery_app.task(name="qcopilot.workflow.qgis_health")
def qgis_health_task() -> dict[str, Any]:
    settings = get_settings()
    _bootstrap_qgis()
    from qgis.core import Qgis, QgsApplication

    try:
        import osgeo  # noqa: F401
    except ImportError:
        gdal_available = False
    else:
        gdal_available = True

    return {
        "worker_name": socket.gethostname(),
        "qgis": True,
        "qgis_version": Qgis.QGIS_VERSION,
        "native_buffer": QgsApplication.processingRegistry().algorithmById("native:buffer")
        is not None,
        "gdal": gdal_available,
        "queue": settings.celery_qgis_queue,
    }
