"""Real HTTP Mission pause/resume/cancel control E2E."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE = "http://127.0.0.1:8002/api/v1/missions"
SLOW_TOOL = "mcp.stage85_http_flaky.slow_read"


def call(method: str, path: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        BASE + path,
        method=method,
        data=body,
        headers={"Content-Type": "application/json", "X-Project-Id": "project_001"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def plan() -> dict:
    return {
        "mission_goal": "验证 Mission 暂停、恢复和取消",
        "project_id": "project_001",
        "steps": [
            {
                "step_id": "slow_mcp",
                "step_type": "mcp",
                "agent_id": "mcp_agent",
                "goal": "读取慢速外部只读 MCP 数据",
                "dependencies": [],
                "allowed_tools": [SLOW_TOOL],
                "input_refs": [],
                "output_contract": {"type": "mcp_evidence"},
                "evidence_policy": {"required_refs": ["mcp_execution"]},
                "budget": {"max_tool_calls": 1, "timeout_seconds": 30},
                "confirmation_policy": {},
                "optional": False,
            }
        ],
        "budget": {"max_tool_calls": 1, "max_mcp_calls": 1, "max_delegations": 1},
    }


def start_mission(tag: str) -> str:
    mission_id = f"mission_stage9_control_{tag}"
    run_id = f"mission_run_stage9_control_{tag}"
    call("POST", "", {"mission_id": mission_id, "run_id": run_id, "plan": plan()})
    call_payload = {
        "calls_by_step": {
            "slow_mcp": [
                {
                    "tool_id": SLOW_TOOL,
                    "params": {
                        "project_id": "project_001",
                        "delay_seconds": 5.0,
                    },
                }
            ]
        },
        "context": {
            "user_id": "user_admin",
            "project_id": "project_001",
            "task_id": f"control_{tag}",
            "permissions": ["mcp.tool.execute"],
        },
        "permission_snapshot": {
            "user_id": "user_admin",
            "project_id": "project_001",
            "allowed_tool_ids": [SLOW_TOOL],
        },
    }
    call("POST", f"/runs/{run_id}/start", call_payload)
    return run_id


def wait(run_id: str, expected: set[str], timeout: int = 60) -> dict:
    deadline = time.time() + timeout
    snapshot = call("GET", f"/runs/{run_id}")
    while time.time() < deadline:
        snapshot = call("GET", f"/runs/{run_id}")
        if snapshot["data"]["run"]["status"] in expected:
            return snapshot
        time.sleep(0.5)
    raise RuntimeError(f"control run did not reach {expected}: {snapshot}")


def main() -> None:
    pause_run = start_mission(uuid4().hex[:12])
    time.sleep(0.5)
    paused = call("POST", f"/runs/{pause_run}/pause")["data"]
    if paused["run"]["status"] != "paused":
        raise RuntimeError(f"pause failed: {paused}")
    time.sleep(1)
    still_paused = call("GET", f"/runs/{pause_run}")["data"]
    if still_paused["run"]["status"] != "paused":
        raise RuntimeError(f"paused run scheduled new work: {still_paused}")
    resumed = call("POST", f"/runs/{pause_run}/resume")["data"]
    completed = wait(pause_run, {"completed", "failed", "cancelled"})
    if completed["data"]["run"]["status"] != "completed":
        raise RuntimeError(f"resume failed: {completed}")

    cancel_run = start_mission(uuid4().hex[:12])
    time.sleep(0.5)
    cancelled = call("POST", f"/runs/{cancel_run}/cancel")["data"]
    cancelled_final = wait(cancel_run, {"cancelled", "completed", "failed"})
    if cancelled_final["data"]["run"]["status"] != "cancelled":
        raise RuntimeError(f"cancel failed: {cancelled_final}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "pause_resume": {
            "run_id": pause_run,
            "paused_status": paused["run"]["status"],
            "resumed_status": resumed["run"]["status"],
            "final_status": completed["data"]["run"]["status"],
        },
        "cancel": {
            "run_id": cancel_run,
            "request_status": cancelled["run"]["status"],
            "final_status": cancelled_final["data"]["run"]["status"],
        },
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = Path("runtime/stage9/evidence/stage9-control-e2e.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
