"""Execute the Stage 7.5 real GIS workflow and collect Artifact evidence."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.persistence import WorkflowPersistence  # noqa: E402

PROJECT_ID = "project_001"
API = os.environ.get("QCOPILOT_STAGE75_API", "http://127.0.0.1:8002/api/v1")
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot"
)
ACCESS_TOKEN = ""


def _request(method: str, path: str, payload: dict | None = None) -> dict:
    body = None
    headers = {"Accept": "application/json"}
    if ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {ACCESS_TOKEN}"
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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


def _login(password: str) -> str:
    body = json.dumps(
        {"identifier": "admin", "password": password, "remember": False},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{API}/auth/login",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return str(json.loads(response.read())["data"]["access_token"])
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"admin login failed: HTTP {exc.code} {detail}") from exc


def _seed_artifacts() -> tuple[dict, dict]:
    snapshot = WorkflowPersistence(DATABASE_URL).load_run_snapshot("stage75_seed_inputs_run")
    if snapshot is None:
        raise RuntimeError("Stage 7.5 seed workflow snapshot is missing")
    records = {item["artifact_type"]: item for item in snapshot["artifacts"]}
    vector = records.get("vector")
    raster = records.get("raster")
    if vector is None or raster is None:
        raise RuntimeError("Stage 7.5 seed vector/raster artifacts are missing")
    return vector, raster


def _payload(vector: dict, raster: dict) -> dict:
    workflow_id = f"stage75_derived_{uuid4().hex[:12]}"
    return {
        "workflow": {
            "workflow_id": workflow_id,
            "version": 1,
            "name": "Stage 7.5 真实坡度与断裂缓冲分析",
            "description": "真实 Celery/GDAL-compatible rasterio + GeoPandas workflow",
            "project_id": PROJECT_ID,
            "inputs": [],
            "nodes": [
                {
                    "id": "fault_buffer",
                    "tool_name": "vector.buffer",
                    "tool_version": "v1",
                    "label": "断裂缓冲",
                    "inputs": {"input": {"layer_id": "stage75_faults"}},
                    "params": {"distance": 120.0, "distance_unit": "m", "segments": 8},
                    "retry_policy": {"max_attempts": 1},
                },
                {
                    "id": "slope_raster",
                    "tool_name": "raster.slope",
                    "tool_version": "v1",
                    "label": "坡度计算",
                    "inputs": {"dem": {"layer_id": "stage75_dem"}},
                    "params": {"unit": "degree"},
                    "retry_policy": {"max_attempts": 1},
                },
            ],
            "edges": [],
            "outputs": [
                {
                    "name": "vector_buffer",
                    "data_type": "AnyVector",
                    "source_node_id": "fault_buffer",
                    "source_port": "output",
                    "required": True,
                },
                {
                    "name": "slope_raster",
                    "data_type": "AnyRaster",
                    "source_node_id": "slope_raster",
                    "source_port": "output",
                    "required": True,
                },
            ],
            "metadata": {"stage": "stage7.5", "real_validation": True},
            "created_by": "stage75-real-e2e",
            "source_type": "manual",
        },
        "project_id": PROJECT_ID,
        "selected_layers": [
            {
                "id": "stage75_faults",
                "project_id": PROJECT_ID,
                "name": "脱敏断裂线",
                "layer_type": "vector",
                "geometry_type": "LineString",
                "crs": "EPSG:3857",
                "format": "geojson",
                "storage_uri": vector["storage_uri"],
                "bbox": [0.0, 0.0, 1800.0, 1800.0],
                "fields": {"fault_id": "string", "class": "string"},
            },
            {
                "id": "stage75_dem",
                "project_id": PROJECT_ID,
                "name": "脱敏 DEM",
                "layer_type": "raster",
                "crs": "EPSG:3857",
                "format": "tif",
                "storage_uri": raster["storage_uri"],
                "bbox": raster["bbox"],
                "raster": {
                    "width": 64,
                    "height": 64,
                    "band_count": 1,
                    "dtype": "float32",
                    "resolution_x": 100,
                    "resolution_y": 100,
                    "crs": "EPSG:3857",
                    "bbox": raster["bbox"],
                },
            },
        ],
        "input_values": {
            "stage75_faults": vector["id"],
            "stage75_dem": raster["id"],
        },
        "confirmed": True,
    }


def run() -> dict:
    global ACCESS_TOKEN
    password = os.environ.get("QCOPILOT_TEST_ADMIN_PASSWORD")
    if not password:
        raise RuntimeError("QCOPILOT_TEST_ADMIN_PASSWORD is required for authenticated E2E")
    ACCESS_TOKEN = _login(password)
    vector, raster = _seed_artifacts()
    accepted = _request("POST", "/workflows/execute", _payload(vector, raster))
    run_id = accepted["data"]["run_id"]
    deadline = time.monotonic() + 120
    snapshot: dict | None = None
    while time.monotonic() < deadline:
        snapshot = _request("GET", f"/workflow-runs/{run_id}")["data"]
        if snapshot["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(1)
    if snapshot is None or snapshot["status"] != "completed":
        raise RuntimeError(f"real workflow did not complete: {snapshot}")
    artifact_snapshot = WorkflowPersistence(DATABASE_URL).load_run_snapshot(run_id)
    if artifact_snapshot is None:
        raise RuntimeError("completed workflow snapshot could not be recovered")
    outputs = artifact_snapshot["run"]["output_artifacts_json"]
    output_records = artifact_snapshot["artifacts"]
    payload = {
        "workflow_run_id": run_id,
        "workflow_id": artifact_snapshot["definition"].workflow_id,
        "status": snapshot["status"],
        "node_statuses": snapshot["node_statuses"],
        "outputs": outputs,
        "artifacts": output_records,
        "source_inputs": {"vector": vector, "raster": raster},
    }
    evidence_path = Path(
        os.environ.get(
            "QCOPILOT_STAGE75_EVIDENCE_DIR",
            str(Path(__file__).resolve().parents[2] / "runtime" / "stage75" / "evidence"),
        )
    )
    evidence_path.mkdir(parents=True, exist_ok=True)
    (evidence_path / "stage10-workflow.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=True, indent=2, default=str))
