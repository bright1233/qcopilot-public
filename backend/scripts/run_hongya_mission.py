"""Run a real Hongya Mission through the QCopilot HTTP/Mission Worker path."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.data_query.results import QueryResultStore

API_ROOT = "http://127.0.0.1:8002/api/v1"
BASE = f"{API_ROOT}/missions"
PROJECT_ID = "project_hongya_geohazard"
EVIDENCE_FILE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "sichuan_hongya_geohazard_closure"
    / "metadata"
    / "hongya_mission_run.json"
)
ACCESS_TOKEN = ""


def request(method: str, path: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Project-Id": PROJECT_ID,
    }
    if ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {ACCESS_TOKEN}"
    req = urllib.request.Request(
        BASE + path,
        data=body,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"Mission API {method} {path} failed: {exc.code} {detail}") from exc


def login(password: str) -> str:
    body = json.dumps(
        {"identifier": "admin", "password": password, "remember": True},
        ensure_ascii=False,
    ).encode()
    req = urllib.request.Request(
        f"{API_ROOT}/auth/login",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return str(json.loads(response.read())["data"]["access_token"])
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"Admin login failed: {exc.code} {detail}") from exc


def main() -> None:
    global ACCESS_TOKEN
    password = os.environ.get("QCOPILOT_TEST_ADMIN_PASSWORD")
    if not password:
        raise RuntimeError("QCOPILOT_TEST_ADMIN_PASSWORD is required for authenticated E2E")
    ACCESS_TOKEN = login(password)
    tag = uuid4().hex[:12]
    mission_id = f"mission_hongya_{tag}"
    run_id = f"mission_run_hongya_{tag}"
    plan = {
        "mission_goal": "统计洪雅县地质灾害隐患点并保存可追溯 Mission 证据",
        "project_id": PROJECT_ID,
        "steps": [
            {
                "step_id": "data",
                "step_type": "data",
                "agent_id": "data_agent",
                "goal": "查询洪雅县地质灾害隐患点数量",
                "dependencies": [],
                "allowed_tools": ["data.query"],
                "output_contract": {"type": "data_evidence"},
                "evidence_policy": {"required_refs": ["data_query"]},
                "budget": {"max_tool_calls": 1},
                "confirmation_policy": {},
                "optional": False,
            }
        ],
        "budget": {"max_tool_calls": 1, "max_delegations": 1},
        "confirmation_policy": {},
        "metadata": {"scenario_id": "sichuan_hongya_geohazard_closure", "e2e": "real"},
    }
    created = request("POST", "", {"mission_id": mission_id, "run_id": run_id, "plan": plan})
    start_payload = {
        "calls_by_step": {
            "data": [
                {
                    "tool_id": "data.query",
                    "params": {
                        "message": "统计洪雅县地质灾害隐患点数量",
                        "project_id": PROJECT_ID,
                        "data_source_id": "source_hongya_postgis",
                    },
                }
            ]
        },
        "context": {
            "user_id": "user_admin",
            "project_id": PROJECT_ID,
            "task_id": f"hongya_mission_{tag}",
        },
        "permission_snapshot": {
            "user_id": "user_admin",
            "project_id": PROJECT_ID,
            "allowed_tool_ids": ["data.query"],
        },
    }
    first = request("POST", f"/runs/{run_id}/start", start_payload)
    second = request("POST", f"/runs/{run_id}/start", start_payload)
    if first["data"].get("task_id") != second["data"].get("task_id") or not second["data"].get(
        "reused"
    ):
        raise RuntimeError(f"Mission duplicate guard failed: {first}, {second}")

    deadline = time.monotonic() + 90
    snapshot = request("GET", f"/runs/{run_id}")
    while time.monotonic() < deadline:
        snapshot = request("GET", f"/runs/{run_id}")
        status = snapshot["data"]["run"]["status"]
        if status in {"completed", "failed", "cancelled"}:
            break
        time.sleep(1)
    events = request("GET", f"/runs/{run_id}/events?after_sequence=0")
    audit = request("GET", f"/runs/{run_id}/audit?limit=200")
    final_status = snapshot["data"]["run"]["status"]
    if final_status != "completed":
        raise RuntimeError(f"Hongya Mission did not complete: {snapshot}")
    output = snapshot["data"]["steps"]["data"]["output"]
    result_id = str(output["evidence_refs"][0]).split(":", 1)[1]
    query_result = QueryResultStore(settings.stage4_database_url).get(
        result_id, project_id=PROJECT_ID
    )
    if query_result is None or not query_result.rows_json:
        raise RuntimeError(f"persisted query result missing: {result_id}")
    hazard_count = int(query_result.rows_json[0].get("count", -1))
    if hazard_count != 249:
        raise RuntimeError(f"unexpected Hongya hazard count: {hazard_count}")
    result = {
        "status": "REAL_ENV_PASS",
        "mission_id": mission_id,
        "run_id": run_id,
        "created": created,
        "first_start": first,
        "second_start": second,
        "final_status": final_status,
        "event_count": len(events["data"]["items"]),
        "audit_count": len(audit["data"]["items"]),
        "query_result": {
            "result_id": result_id,
            "row_count": query_result.row_count,
            "rows": query_result.rows_json,
            "database": "postgres",
            "schema": settings.stage4_schema_name,
        },
        "snapshot": snapshot["data"],
        "created_at": datetime.now(UTC).isoformat(),
    }
    EVIDENCE_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
