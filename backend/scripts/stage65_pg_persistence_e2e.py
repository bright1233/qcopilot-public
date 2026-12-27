"""Real PostgreSQL persistence/restart probe for Stage 6.5.

Usage (with real DATABASE_URL in the process environment):
    python scripts/stage65_pg_persistence_e2e.py create
    $env:STAGE65_RUN_ID = "..."
    python scripts/stage65_pg_persistence_e2e.py load

This script intentionally has no in-memory repository or mock database path.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence
from app.workflow.schemas import WorkflowDefinition, WorkflowNode


def persistence() -> WorkflowPersistence:
    if settings.workflow_persistence.lower() != "postgres":
        raise RuntimeError("QCOPILOT_WORKFLOW_PERSISTENCE must be postgres")
    repository = WorkflowPersistence(settings.database_url)
    repository.check_connection()
    return repository


def create() -> None:
    repository = persistence()
    suffix = uuid4().hex[:12]
    workflow = WorkflowDefinition(
        workflow_id=f"stage65_pg_{suffix}",
        project_id="project_001",
        name="Stage 6.5 PostgreSQL recovery probe",
        nodes=[
            WorkflowNode(id="node_a", tool_name="vector.fix_geometries"),
            WorkflowNode(id="node_b", tool_name="vector.statistics"),
        ],
    )
    run_id = f"stage65_run_{suffix}"
    repository.save_definition(workflow)
    repository.create_run(run_id, workflow, project_id=workflow.project_id)
    node_a_run_id = repository.save_node_run(
        run_id,
        "node_a",
        "vector.fix_geometries",
        status="completed",
        worker_name="stage65-probe",
        output_json={"success": True, "outputs": {"output": {"id": "stage65_artifact"}}},
        artifact_ids=["stage65_artifact"],
    )
    repository.save_node_run(
        run_id,
        "node_b",
        "vector.statistics",
        status="running",
        worker_name="stage65-probe",
    )
    artifact_root = (
        Path(settings.workflow_artifact_root) if settings.workflow_artifact_root else None
    )
    store = ArtifactStore(artifact_root)
    stored = store.put_bytes(
        b"stage65-artifact",
        project_id=workflow.project_id,
        workflow_run_id=run_id,
        node_run_id="node_a",
        artifact_type="vector",
        file_format="geojson",
        temporary=False,
        provenance={"workflow_id": workflow.workflow_id, "tool_name": "vector.fix_geometries"},
    )
    repository.save_artifact(
        {
            "id": "stage65_artifact",
            "project_id": workflow.project_id,
            "workflow_run_id": run_id,
            "node_run_id": node_a_run_id,
            "artifact_type": stored.ref.artifact_type,
            "format": stored.ref.format,
            "storage_uri": stored.ref.storage_uri,
            "size_bytes": stored.ref.metadata["size_bytes"],
            "checksum": stored.ref.metadata["checksum"],
            "metadata_json": {
                "physical_path": str(
                    store.path_for(stored.ref.id, project_id=workflow.project_id)
                )
            },
            "temporary": False,
            "created_at": stored.created_at,
        }
    )
    repository.update_run(run_id, status="running", execution_context_json={"executor": "celery"})
    repository.record_event(run_id, "workflow.node.completed", {"node_id": "node_a"})
    print(run_id)


def load() -> None:
    run_id = os.environ.get("STAGE65_RUN_ID")
    if not run_id:
        raise RuntimeError("STAGE65_RUN_ID is required")
    snapshot = persistence().load_run_snapshot(run_id)
    if snapshot is None:
        raise RuntimeError(f"run not found: {run_id}")
    statuses = {item["node_id"]: item["status"] for item in snapshot["nodes"]}
    if statuses.get("node_a") != "completed" or statuses.get("node_b") != "running":
        raise RuntimeError(f"unexpected statuses after restart: {statuses}")
    if not snapshot["artifacts"]:
        raise RuntimeError("artifact metadata was not recovered")
    print(
        {
            "run_id": run_id,
            "workflow_id": snapshot["definition"].workflow_id,
            "statuses": statuses,
            "artifacts": len(snapshot["artifacts"]),
            "events": len(snapshot["events"]),
        }
    )


parser = argparse.ArgumentParser()
parser.add_argument("command", choices=("create", "load"))
args = parser.parse_args()
if args.command == "create":
    create()
else:
    load()
