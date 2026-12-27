"""Real production-runtime control E2E for Stage 6.5.

The script talks to the running FastAPI/Celery/PostgreSQL stack.  The
``execution_*`` parameters are bounded worker-side fixtures used to make
otherwise race-prone cancellation and transient retry cases reproducible.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any
from uuid import uuid4

API = "http://127.0.0.1:8001/api/v1"
SOURCE_ARTIFACT = "artifact_86cfef89073f4683ac8de040062079cd"
PROJECT_ID = "project_001"
LAYER_ID = "stage65_faults"


def request(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"{API}{path}", data=body, headers=headers, method=method),
            timeout=30,
        ) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {path}: {detail}") from exc


def workflow_payload(
    label: str,
    *,
    tool_name: str = "vector.buffer",
    params: dict[str, Any] | None = None,
    retry_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    workflow_id = f"stage65_{label}_{uuid4().hex[:8]}"
    return {
        "workflow": {
            "workflow_id": workflow_id,
            "version": 1,
            "name": f"Stage 6.5 {label}",
            "description": "Stage 6.5 real runtime control fixture",
            "project_id": PROJECT_ID,
            "inputs": [],
            "nodes": [
                {
                    "id": "control_node",
                    "tool_name": tool_name,
                    "tool_version": "v1",
                    "label": label,
                    "inputs": {"input": {"layer_id": LAYER_ID}},
                    "params": params or {"distance": 100.0, "distance_unit": "m"},
                    "retry_policy": retry_policy or {"max_attempts": 1},
                    "continue_on_error": False,
                    "metadata": {"stage65_fixture": label},
                }
            ],
            "edges": [],
            "outputs": [
                {
                    "name": "result",
                    "data_type": "AnyVector",
                    "source_node_id": "control_node",
                    "source_port": "output",
                    "required": True,
                }
            ],
            "metadata": {"stage65_fixture": label},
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


def execute(label: str, **kwargs: Any) -> str:
    result = request("POST", "/workflows/execute", workflow_payload(label, **kwargs))
    return result["data"]["run_id"]


def snapshot(run_id: str) -> dict[str, Any]:
    return request("GET", f"/workflow-runs/{run_id}")["data"]


def wait_for(run_id: str, statuses: set[str], timeout: float = 90) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    current = snapshot(run_id)
    while current["status"] not in statuses and time.monotonic() < deadline:
        time.sleep(0.25)
        current = snapshot(run_id)
    if current["status"] not in statuses:
        raise RuntimeError(f"timeout waiting for {run_id}: {current['status']}")
    return current


def wait_for_node_terminal(run_id: str, timeout: float = 30) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    current = snapshot(run_id)
    while time.monotonic() < deadline:
        node_statuses = set(current["node_statuses"].values())
        if node_statuses and node_statuses <= {"cancelled", "completed", "failed"}:
            return current
        time.sleep(0.25)
        current = snapshot(run_id)
    return current


def main() -> None:
    # Keep one default-queue task running so the next task is genuinely queued.
    blocker = execute("queued_blocker", params={"distance": 100.0, "execution_delay_seconds": 15})
    wait_for(blocker, {"running"}, timeout=30)
    queued = execute("queued_cancel")
    request("POST", f"/workflow-runs/{queued}/cancel")

    running = execute(
        "running_cancel", params={"distance": 100.0, "execution_delay_seconds": 30}
    )
    running_initial = wait_for(running, {"running"}, timeout=30)
    request("POST", f"/workflow-runs/{running}/cancel")
    running_result = wait_for_node_terminal(running, timeout=30)
    time.sleep(0.5)
    queued_result = snapshot(queued)

    retry = execute(
        "transient_retry",
        params={"distance": 100.0, "execution_transient_failures": 1},
        retry_policy={
            "max_attempts": 2,
            "backoff_seconds": [0.5],
            "retryable_errors": ["transient fixture"],
        },
    )
    retry_result = wait_for(retry, {"completed", "failed"}, timeout=60)

    deterministic = execute(
        "deterministic_no_retry",
        tool_name="vector.calculate_field",
        params={"field": "fault_id", "expression": "not-allowlisted"},
        retry_policy={
            "max_attempts": 3,
            "backoff_seconds": [0.5, 1.0],
            "retryable_errors": [],
        },
    )
    deterministic_result = wait_for(deterministic, {"completed", "failed"}, timeout=60)

    output = {
        "queued_cancel": {
            "run_id": queued,
            "blocker_run_id": blocker,
            "status": queued_result["status"],
            "events": queued_result["events"],
        },
        "running_cancel": {
            "run_id": running,
            "initial_status": running_initial["status"],
            "final_status": running_result["status"],
            "node_statuses": running_result["node_statuses"],
            "events": running_result["events"],
        },
        "transient_retry": {
            "run_id": retry,
            "status": retry_result["status"],
            "node_statuses": retry_result["node_statuses"],
            "events": retry_result["events"],
            "artifacts": retry_result["artifacts"],
        },
        "deterministic_no_retry": {
            "run_id": deterministic,
            "status": deterministic_result["status"],
            "node_statuses": deterministic_result["node_statuses"],
            "events": deterministic_result["events"],
        },
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
