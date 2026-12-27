"""Real HTTP Mission API E2E: start idempotency, execution, events and audit."""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

BASE = "http://127.0.0.1:8002/api/v1/missions"


def request(method: str, path: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", "X-Project-Id": "project_001"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read())


def main() -> None:
    tag = uuid4().hex[:12]
    mission_id = f"mission_stage9_api_{tag}"
    run_id = f"mission_run_stage9_api_{tag}"
    plan = {
        "mission_goal": "通过 HTTP Mission API 查询真实项目数据",
        "project_id": "project_001",
        "steps": [
            {
                "step_id": "data",
                "step_type": "data",
                "agent_id": "data_agent",
                "goal": "查询 Au 异常点",
                "dependencies": [],
                "allowed_tools": ["data.query"],
                "input_refs": [],
                "output_contract": {"type": "data_evidence"},
                "evidence_policy": {"required_refs": ["data_query"]},
                "budget": {"max_tool_calls": 1},
                "confirmation_policy": {},
                "optional": False,
            }
        ],
        "budget": {"max_tool_calls": 1, "max_delegations": 1},
        "confirmation_policy": {},
        "metadata": {"e2e": "stage9_api_real"},
    }
    created = request("POST", "", {"mission_id": mission_id, "run_id": run_id, "plan": plan})
    start_payload = {
        "calls_by_step": {
            "data": [
                {
                    "tool_id": "data.query",
                    "params": {
                        "message": "查询Au大于100ppb的化探点",
                        "data_source_id": "stage4-postgis-local",
                    },
                }
            ]
        },
        "context": {
            "user_id": "user_admin",
            "project_id": "project_001",
            "task_id": f"mission_api_{tag}",
        },
        "permission_snapshot": {
            "user_id": "user_admin",
            "project_id": "project_001",
            "allowed_tool_ids": ["data.query"],
        },
    }
    first = request("POST", f"/runs/{run_id}/start", start_payload)
    second = request("POST", f"/runs/{run_id}/start", start_payload)
    if first["data"]["task_id"] != second["data"]["task_id"] or not second["data"].get(
        "reused"
    ):
        raise RuntimeError(f"Mission duplicate guard failed: {first}, {second}")
    deadline = time.time() + 90
    run = request("GET", f"/runs/{run_id}")
    while time.time() < deadline:
        run = request("GET", f"/runs/{run_id}")
        if run["data"]["run"]["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(1)
    events = request("GET", f"/runs/{run_id}/events?after_sequence=0")
    audit = request("GET", f"/runs/{run_id}/audit?limit=200")
    if run["data"]["run"]["status"] != "completed":
        raise RuntimeError(f"HTTP Mission did not complete: {run}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "mission_id": mission_id,
        "run_id": run_id,
        "created": created,
        "first_start": first,
        "second_start": second,
        "final_status": run["data"]["run"]["status"],
        "event_count": len(events["data"]["items"]),
        "audit_count": len(audit["data"]["items"]),
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = Path("runtime/stage9/evidence/stage9-api-e2e.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
