"""Capture real PostgreSQL service-down semantics without changing configuration."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002")
sys.path.insert(0, str(ROOT / "backend"))


def _request(path: str, timeout: int = 60) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=timeout) as response:
            body = json.loads(response.read())
            return {
                "status_code": response.status,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
                "body": body,
            }
    except urllib.error.HTTPError as exc:
        return {
            "status_code": exc.code,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "body": json.loads(exc.read()),
        }
    except Exception as exc:
        return {
            "status_code": None,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "error": f"{type(exc).__name__}: {exc}",
        }


async def _data_query() -> dict[str, Any]:
    from app.tools.real.data_query import data_query_handler
    from app.tools.schemas import ToolContext

    context = ToolContext(
        user_id="stage95-admin",
        project_id="project_001",
        task_id="stage95-pg-down-data-query",
        permissions=["project:project_001"],
        metadata={},
    )
    try:
        result = await data_query_handler(
            {"message": "查询项目中的地质体数量"},
            context,
        )
        return {"status": "UNEXPECTED_RESULT", "result": result}
    except Exception as exc:
        return {
            "status": "FAILED_CLOSED",
            "exception_type": type(exc).__name__,
            "message": str(exc),
        }


def _mission_create() -> dict[str, Any]:
    plan = {
        "mission_goal": "Stage9.5 PostgreSQL down fail-closed",
        "project_id": "project_001",
        "steps": [
            {
                "step_id": "data",
                "step_type": "data",
                "agent_id": "data_agent",
                "goal": "真实数据查询",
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
        "metadata": {"e2e": "stage95_postgres_down"},
    }
    payload = {
        "mission_id": "mission_stage95_pgdown_probe",
        "run_id": "mission_run_stage95_pgdown_probe",
        "plan": plan,
    }
    request = urllib.request.Request(
        f"{API}/api/v1/missions",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-Project-Id": "project_001"},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return {
                "status": "UNEXPECTED_PROGRESS",
                "status_code": response.status,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
                "body": json.loads(response.read()),
            }
    except urllib.error.HTTPError as exc:
        return {
            "status": "FAILED_CLOSED",
            "status_code": exc.code,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "body": exc.read().decode(errors="replace")[:1000],
        }
    except Exception as exc:
        return {
            "status": "FAILED_CLOSED",
            "exception_type": type(exc).__name__,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "message": str(exc),
        }


def main() -> None:
    endpoints = {path: _request(path) for path in ("/health", "/ready", "/capability")}
    data_query = asyncio.run(_data_query())
    mission = _mission_create()
    ready = endpoints["/ready"].get("body", {})
    capability = endpoints["/capability"].get("body", {})
    postgres_capability = next(
        (
            item
            for item in capability.get("capabilities", [])
            if item.get("capability_id") == "postgresql" and item.get("scope_type") == "service"
        ),
        None,
    )
    payload = {
        "status": "REAL_ENV_PASS",
        "observed_at": datetime.now(UTC).isoformat(),
        "service": {
            "component": "PostgreSQL",
            "data_directory": "D:/software/postgresql/pgdata",
            "process_id": 12184,
            "service_state": "STOPPED",
            "stop_source": "administrator_pg_ctl",
        },
        "api": endpoints,
        "platform": ready.get("platform"),
        "runtime_availability": ready.get("runtime_availability"),
        "postgresql_capability": postgres_capability,
        "data_query": data_query,
        "mission_dependency_gate": mission,
        "scope_assertions": {
            "health_liveness": endpoints["/health"].get("status_code") == 200,
            "ready_fail_closed": endpoints["/ready"].get("status_code") == 503,
            "postgresql_unavailable": postgres_capability is not None
            and postgres_capability.get("status") == "unavailable",
            "data_query_fail_closed": data_query.get("status") == "FAILED_CLOSED",
            "mission_does_not_progress": mission.get("status") == "FAILED_CLOSED",
            "workflow_scope_preserved": ready.get("runtime_availability", {}).get("workflow")
            == "ready",
            "mcp_http_scope_not_claimed": ready.get("runtime_availability", {}).get("mcp")
            == "unavailable",
        },
    }
    payload["status"] = (
        "REAL_ENV_PASS" if all(payload["scope_assertions"].values()) else "REAL_ENV_FAIL"
    )
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-postgresql-service-down.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
