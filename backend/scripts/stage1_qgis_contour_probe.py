"""Execute a real GDAL contour task through the isolated QGIS Celery worker."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import rasterio
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.platform.jobs.celery_app import celery_app  # noqa: E402
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402


def _source_artifact(project_id: str) -> tuple[str, str, float]:
    store = ArtifactStore(Path(settings.workflow_artifact_root))
    statement = text(
        """
        SELECT id, workflow_run_id
        FROM workflow_artifacts
        WHERE project_id = :project_id AND artifact_type = 'raster'
        ORDER BY created_at DESC
        LIMIT 100
        """
    )
    with create_engine(settings.database_url, pool_pre_ping=True).connect() as connection:
        rows = connection.execute(statement, {"project_id": project_id}).mappings().all()
    for row in rows:
        path = store.path_for_external(str(row["id"]))
        with rasterio.open(path) as dataset:
            values = dataset.read(1, masked=True)
            minimum, maximum = float(values.min()), float(values.max())
        if maximum > minimum:
            return str(row["id"]), str(row["workflow_run_id"]), (maximum - minimum) / 4
    raise RuntimeError("no non-constant managed raster artifact is available")


def main() -> None:
    project_id = "project_001"
    source_id, workflow_run_id, interval = _source_artifact(project_id)
    result = celery_app.send_task(
        "qcopilot.workflow.qgis_contour",
        args=[source_id, project_id, workflow_run_id, interval],
        queue=settings.celery_qgis_queue,
    )
    output = result.get(timeout=240)
    repository = WorkflowPersistence(settings.database_url)
    artifact = repository.get_artifact(output["artifact_id"], project_id=project_id)
    path = ArtifactStore(Path(settings.workflow_artifact_root)).path_for_external(
        output["artifact_id"]
    )
    if artifact is None or output.get("feature_count", 0) <= 0 or path.stat().st_size <= 0:
        raise RuntimeError(f"invalid QGIS contour artifact: {output}")
    print(
        json.dumps(
            {
                "status": "REAL_ENV_PASS",
                "task_id": result.id,
                "source_artifact_id": source_id,
                "artifact_id": output["artifact_id"],
                "feature_count": output["feature_count"],
                "size_bytes": path.stat().st_size,
                "provenance_tool": artifact["metadata"]["provenance"]["tool_name"],
            },
            ensure_ascii=True,
        )
    )


if __name__ == "__main__":
    main()
