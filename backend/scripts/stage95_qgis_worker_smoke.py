"""Run the real QGIS Worker native:buffer contract and verify its Artifact."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
PROJECT_ID = "project_001"


def main() -> None:
    repository = WorkflowPersistence(DATABASE_URL)
    repository.check_connection()
    snapshots = [
        item
        for item in repository.list_run_snapshots(PROJECT_ID)
        if item.get("run", {}).get("status") == "completed"
        and "vector_buffer" in (item.get("run", {}).get("output_artifacts_json") or {})
    ]
    if not snapshots:
        raise RuntimeError("a completed real vector Workflow Artifact is required")
    source = snapshots[-1]
    source_id = source["run"]["output_artifacts_json"]["vector_buffer"]["id"]
    # Reuse the durable completed Workflow run so the Worker Artifact has a
    # real PostgreSQL foreign-key parent; no synthetic run is introduced.
    workflow_run_id = source["run"]["id"]
    result = celery_app.send_task(
        "qcopilot.workflow.qgis",
        args=[source_id, PROJECT_ID, workflow_run_id, 2000.0],
        queue="gis.qgis",
    )
    output = result.get(timeout=240)
    artifact_id = output.get("artifact_id")
    if not artifact_id:
        raise RuntimeError(f"QGIS Worker returned no Artifact: {output}")
    artifact = repository.get_artifact(artifact_id, project_id=PROJECT_ID)
    if artifact is None:
        raise RuntimeError("QGIS Worker Artifact is not persisted in PostgreSQL")
    store = ArtifactStore(Path(os.environ.get("QCOPILOT_ARTIFACT_ROOT", "")) or None)
    path = store.path_for_external(artifact_id)
    if not path.exists() or path.stat().st_size <= 0:
        raise RuntimeError("QGIS Worker Artifact file is missing or empty")
    evidence = {
        "status": "REAL_ENV_PASS",
        "runtime": "Celery -> gis.qgis -> PyQGIS Processing native:buffer",
        "source_workflow_run_id": source["run"]["id"],
        "source_artifact_id": source_id,
        "workflow_run_id": workflow_run_id,
        "artifact_id": artifact_id,
        "artifact_path": str(path),
        "artifact_size_bytes": path.stat().st_size,
        "feature_count": output.get("feature_count"),
        "provenance": artifact.get("metadata", {}).get("provenance", {}),
        "checked_at": datetime.now(UTC).isoformat(),
    }
    target = Path(__file__).resolve().parents[2] / "runtime" / "stage95" / "evidence"
    target.mkdir(parents=True, exist_ok=True)
    (target / "stage95-qgis-worker-smoke.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    # Windows PowerShell commonly exposes a GBK stdout stream.  Evidence is
    # JSON and must remain printable even when the QGIS distribution name
    # contains a non-ASCII character.
    print(json.dumps(evidence, ensure_ascii=True, indent=2, default=str))


if __name__ == "__main__":
    main()
