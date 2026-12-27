"""Validate restart/resume and artifact recovery against the live runtime."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reporting.events import PostgresReportEventRepository  # noqa: E402
from app.reporting.resolvers import (  # noqa: E402
    ProjectContextResolver,
    WorkflowArtifactResolver,
)
from app.reporting.runtime import PostgresReportRuntimeRepository  # noqa: E402
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
ARTIFACT_ROOT = Path(
    os.environ.get(
        "QCOPILOT_ARTIFACT_ROOT",
        str(Path(__file__).resolve().parents[2] / "runtime/stage75/artifacts"),
    )
)
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = ROOT / "runtime" / "stage75" / "evidence"
REPORT_RUNS = [
    "report_run_fa4d75ac345242db",
    "report_run_7261ec12f8f94c8e",
    "report_run_29c12bf9ad4c4e00",
]


def _ready() -> dict[str, Any]:
    with urllib.request.urlopen("http://127.0.0.1:8002/ready", timeout=10) as response:
        return json.loads(response.read())


def _artifact_recovery() -> dict[str, Any]:
    persistence = WorkflowPersistence(DATABASE_URL)
    snapshot = persistence.load_run_snapshot("workflow_run_81b37b135c2c4691")
    if snapshot is None:
        raise RuntimeError("real completed Workflow snapshot is missing")
    outputs = snapshot["run"]["output_artifacts_json"]
    resolver = WorkflowArtifactResolver(
        database_url=DATABASE_URL,
        persistence=persistence,
        artifact_store=ArtifactStore(ARTIFACT_ROOT),
    )
    recovered = {}
    for key in ("vector_buffer", "slope_raster"):
        artifact_id = str(outputs[key]["id"])
        result = resolver.resolve(artifact_id, project_id="project_001")
        recovered[key] = {
            "artifact_id": artifact_id,
            "status": result.status,
            "managed_path": result.managed_path,
            "exists": bool(result.managed_path and Path(result.managed_path).is_file()),
            "checksum": result.artifact.get("checksum") if result.artifact else None,
        }
    return recovered


def _report_recovery(repository: PostgresReportRuntimeRepository) -> dict[str, Any]:
    event_repository = PostgresReportEventRepository(DATABASE_URL)
    result: dict[str, Any] = {}
    for run_id in REPORT_RUNS:
        run = repository.get_run(run_id)
        if run is None:
            raise RuntimeError(f"report run missing after backend restart: {run_id}")
        events = event_repository.list_events(run_id)
        sequences = [int(item["sequence"]) for item in events]
        report_file = (
            ROOT
            / "runtime"
            / "stage75"
            / "artifacts"
            / "reports"
            / f"{run_id}.docx"
        )
        result[run_id] = {
            "status": run.status,
            "progress": run.progress,
            "event_count": len(events),
            "event_sequences_unique": len(sequences) == len(set(sequences)),
            "event_sequences_ordered": sequences == sorted(sequences),
            "docx_exists": bool(report_file and report_file.is_file()),
            "docx_sha256": hashlib.sha256(report_file.read_bytes()).hexdigest()
            if report_file and report_file.is_file()
            else None,
            "pdf_expected_absent": not (
                report_file and report_file.with_suffix(".pdf").is_file()
            ),
        }
    return result


def run() -> dict[str, Any]:
    ready = _ready()
    repository = PostgresReportRuntimeRepository(DATABASE_URL)
    inspect = celery_app.control.inspect(timeout=2)
    active_queues = inspect.active_queues() or {}
    report_workers = {
        worker: [queue.get("name") for queue in queues]
        for worker, queues in active_queues.items()
        if any(queue.get("name") == "report.default" for queue in queues)
    }
    project = ProjectContextResolver(database_url=DATABASE_URL).resolve(
        "project_001", user_id="stage75-user-a", permissions=["project:project_001"]
    )
    payload = {
        "backend_restart_resume": {
            "ready": ready,
            "project_context_status": project.status,
            "report_runs": _report_recovery(repository),
        },
        "worker_restart_resume": {
            "report_workers": report_workers,
            "report_worker_ready": bool(report_workers),
            "real_report_runs_recovered": len(_report_recovery(repository)),
        },
        "artifact_recovery": _artifact_recovery(),
    }
    payload["gates"] = {
        "backend_ready": ready.get("status") == "ready",
        "postgres": ready.get("database_connected") is True,
        "rabbitmq": ready.get("rabbitmq_connected") is True,
        "celery": ready.get("celery_worker_ready") is True,
        "report_worker": ready.get("report_worker_ready") is True,
        "project_context": project.status == "resolved",
        "workflow_artifacts": all(
            item["status"] == "resolved" and item["exists"]
            for item in payload["artifact_recovery"].values()
        ),
        "report_docx_recovered": all(
            item["status"] in {"completed", "docx_ready_pdf_failed"}
            and item["docx_exists"]
            for item in payload["backend_restart_resume"]["report_runs"].values()
        ),
        "event_order": all(
            item["event_sequences_unique"] and item["event_sequences_ordered"]
            for item in payload["backend_restart_resume"]["report_runs"].values()
        ),
    }
    payload["overall"] = all(payload["gates"].values())
    output = EVIDENCE_ROOT / "stage16-17-recovery.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=True, indent=2))
