"""Create and verify a real multi-node Celery worker restart/resume run."""

from __future__ import annotations

import json
import sys
import time
from typing import Any
from uuid import uuid4

from stage65_control_e2e import (
    LAYER_ID,
    PROJECT_ID,
    SOURCE_ARTIFACT,
    request,
    snapshot,
)


def payload() -> dict[str, Any]:
    workflow_id = f"stage65_restart_{uuid4().hex[:8]}"
    node_a = {
        "id": "node_a",
        "tool_name": "vector.buffer",
        "tool_version": "v1",
        "label": "completed before worker restart",
        "inputs": {"input": {"layer_id": LAYER_ID}},
        "params": {"distance": 10.0, "distance_unit": "m"},
        "retry_policy": {"max_attempts": 1},
    }
    node_b = {
        "id": "node_b",
        "tool_name": "vector.buffer",
        "tool_version": "v1",
        "label": "running during worker restart",
        "inputs": {"input": {"source_node_id": "node_a", "source_port": "output"}},
        "params": {"distance": 20.0, "distance_unit": "m", "execution_delay_seconds": 30},
        "retry_policy": {"max_attempts": 2, "retryable_errors": ["WorkerLost"]},
    }
    return {
        "workflow": {
            "workflow_id": workflow_id,
            "version": 1,
            "name": "Stage 6.5 Worker Restart Resume",
            "description": "Real worker kill and PostgreSQL resume fixture",
            "project_id": PROJECT_ID,
            "inputs": [],
            "nodes": [node_a, node_b],
            "edges": [
                {
                    "id": "edge_a_b",
                    "source_node_id": "node_a",
                    "source_port": "output",
                    "target_node_id": "node_b",
                    "target_port": "input",
                }
            ],
            "outputs": [
                {
                    "name": "result",
                    "data_type": "AnyVector",
                    "source_node_id": "node_b",
                    "source_port": "output",
                    "required": True,
                }
            ],
            "metadata": {"stage65_fixture": "worker_restart_resume"},
            "created_by": "stage65-e2e",
            "source_type": "manual",
        },
        "project_id": PROJECT_ID,
        "selected_layers": [
            {
                "id": LAYER_ID,
                "project_id": PROJECT_ID,
                "name": "Stage 6.5 faults",
                "layer_type": "vector",
                "geometry_type": "LineString",
                "crs": "EPSG:3857",
                "format": "geojson",
                "storage_uri": f"artifact://{SOURCE_ARTIFACT}",
                "bbox": [-100.0, -50.0, 100.0, 50.0],
                "fields": {"fault_id": "integer"},
                "metadata": {"source_artifact_id": SOURCE_ARTIFACT},
            }
        ],
        "input_values": {LAYER_ID: SOURCE_ARTIFACT},
        "confirmed": True,
    }


def wait_for_interrupted(run_id: str, timeout: float = 45) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    current = snapshot(run_id)
    while time.monotonic() < deadline:
        if (
            current["node_statuses"].get("node_a") == "completed"
            and current["node_statuses"].get("node_b") == "running"
        ):
            return current
        time.sleep(0.25)
        current = snapshot(run_id)
    raise RuntimeError(f"workflow did not reach A completed/B running: {current}")


def create() -> None:
    response = request("POST", "/workflows/execute", payload())
    run_id = response["data"]["run_id"]
    current = wait_for_interrupted(run_id)
    print(json.dumps({"run_id": run_id, "before_kill": current}, ensure_ascii=False))


def verify(run_id: str) -> None:
    deadline = time.monotonic() + 90
    current = snapshot(run_id)
    while (
        current["status"] not in {"completed", "failed", "cancelled"}
        and time.monotonic() < deadline
    ):
        time.sleep(0.5)
        current = snapshot(run_id)
    resumed = False
    if current["status"] != "completed":
        request("POST", f"/workflow-runs/{run_id}/resume")
        resumed = True
        current = snapshot(run_id)
        while (
            current["status"] not in {"completed", "failed", "cancelled"}
            and time.monotonic() < deadline
        ):
            time.sleep(0.5)
            current = snapshot(run_id)
    print(
        json.dumps(
            {
                "run_id": run_id,
                "explicit_resume_called": resumed,
                "after_restart": current,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in {"create", "verify"}:
        raise SystemExit("usage: stage65_worker_restart_resume.py create | verify RUN_ID")
    if sys.argv[1] == "create" and len(sys.argv) == 2:
        create()
    elif sys.argv[1] == "verify" and len(sys.argv) == 3:
        verify(sys.argv[2])
    else:
        raise SystemExit("usage: stage65_worker_restart_resume.py create | verify RUN_ID")
