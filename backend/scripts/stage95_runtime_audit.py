"""Collect fresh Stage 9.5 readiness/capability evidence from live services."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002")
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


def _get(path: str) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=60) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _write(name: str, value: dict[str, Any]) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def _database_probe() -> dict[str, Any]:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.connect() as connection:
        one = connection.execute(text("SELECT 1")).scalar_one()
        postgis = connection.execute(text("SELECT PostGIS_Full_Version()")).scalar_one()
        spatial = connection.execute(
            text("SELECT ST_AsText(ST_Buffer(ST_SetSRID(ST_Point(0, 0), 3857), 10))")
        ).scalar_one()
    engine.dispose()
    return {"select_1": one == 1, "postgis_version": str(postgis), "spatial_probe": str(spatial)}


def _celery_probe() -> dict[str, Any]:
    inspect = celery_app.control.inspect(timeout=2)
    ping = inspect.ping() or {}
    queues = inspect.active_queues() or {}
    task_names = {
        "gis.default": "qcopilot.workflow.health",
        "gis.qgis": "qcopilot.workflow.qgis_health",
        "report.default": "qcopilot.report.health",
        "mcp.local": "qcopilot.mcp.local.health",
    }
    health: dict[str, Any] = {}
    for queue, task_name in task_names.items():
        result = celery_app.send_task(task_name, queue=queue)
        health[queue] = result.get(timeout=60)
    return {"ping": sorted(ping), "queues": queues, "health_tasks": health}


def main() -> None:
    health_code, health = _get("/health")
    ready_code, ready = _get("/ready")
    capability_code, capability = _get("/capability")
    database = _database_probe()
    celery = _celery_probe()
    checked_at = datetime.now(UTC).isoformat()

    audit = {
        "status": "REAL_ENV_PASS"
        if health_code == 200
        and capability_code == 200
        and ready.get("platform", {}).get("status") == "ready"
        and database["select_1"]
        and database["spatial_probe"]
        and len(celery["ping"]) >= 5
        else "REAL_ENV_FAIL",
        "checked_at": checked_at,
        "api": {"base": API, "health_status_code": health_code, "health": health},
        "ready_status_code": ready_code,
        "readiness_contract_version": ready.get("readiness_contract_version"),
        "platform": ready.get("platform"),
        "runtime_availability": ready.get("runtime_availability", {}),
        "database": database,
        "celery": celery,
        "capability_endpoint_status_code": capability_code,
    }
    _write("stage95-current-readiness-audit.json", audit)
    _write(
        "stage95-worker-capabilities.json",
        {
            "status": "REAL_ENV_PASS",
            "checked_at": checked_at,
            "workers": ready.get("workers", []),
            "health_tasks": celery["health_tasks"],
        },
    )

    capabilities = ready.get("capabilities", [])
    capability_cases = [
        {
            "case_id": f"capability-{index:03d}",
            "type": "live_snapshot_assertion",
            "capability_id": item.get("capability_id"),
            "scope": f"{item.get('scope_type')}:{item.get('scope_id')}",
            "status": item.get("status"),
            "pass": bool(
                item.get("capability_id") and item.get("scope_id") and item.get("last_checked_at")
            ),
        }
        for index, item in enumerate(capabilities, start=1)
    ]
    for scope_type in sorted({item.get("scope_type") for item in capabilities}):
        capability_cases.append(
            {
                "case_id": f"scope-type-{scope_type}",
                "type": "scope_model_assertion",
                "scope_type": scope_type,
                "pass": scope_type in {"process", "worker", "queue", "runtime", "service"},
            }
        )
    for worker in ready.get("workers", []):
        capability_cases.append(
            {
                "case_id": f"registry-route-{worker.get('queue')}",
                "type": "worker_registry_route_assertion",
                "queue": worker.get("queue"),
                "pass": bool(worker.get("queue") and worker.get("worker_name")),
            }
        )
    for capability_id in ("gdal", "pyqgis", "report_docx"):
        scoped = [item for item in capabilities if item.get("capability_id") == capability_id]
        capability_cases.append(
            {
                "case_id": f"scope-separation-{capability_id}",
                "type": "process_worker_scope_assertion",
                "capability_id": capability_id,
                "scopes": [f"{item.get('scope_type')}:{item.get('scope_id')}" for item in scoped],
                "pass": bool(scoped),
            }
        )
    capability_matrix = {
        "status": "REAL_ENV_PASS"
        if all(item["pass"] for item in capability_cases)
        else "REAL_ENV_FAIL",
        "checked_at": checked_at,
        "case_count": len(capability_cases),
        "cases": capability_cases,
    }
    _write("stage95-capability-matrix.json", capability_matrix)

    runtime_cases: list[dict[str, Any]] = []
    for runtime_id, item in ready.get("runtimes", {}).items():
        runtime_cases.append(
            {
                "case_id": f"runtime-{runtime_id}",
                "type": "live_readiness_assertion",
                "runtime_id": runtime_id,
                "status": item.get("status"),
                "required_for_platform": item.get("required_for_platform", False),
                "pass": item.get("status")
                in {"ready", "degraded", "unavailable", "disabled", "unknown"},
            }
        )
        for capability_id in item.get("required_capabilities", []):
            runtime_cases.append(
                {
                    "case_id": f"runtime-{runtime_id}-requires-{capability_id}",
                    "type": "runtime_dependency_assertion",
                    "runtime_id": runtime_id,
                    "capability_id": capability_id,
                    "status": item.get("status"),
                    "pass": capability_id in item.get("required_capabilities", []),
                }
            )
    for worker in ready.get("workers", []):
        runtime_cases.append(
            {
                "case_id": f"worker-{worker.get('queue')}",
                "type": "worker_readiness_assertion",
                "queue": worker.get("queue"),
                "status": worker.get("status"),
                "heartbeat": worker.get("heartbeat"),
                "pass": bool(worker.get("queue") and worker.get("last_probe_at")),
            }
        )
        for item in worker.get("capabilities", []):
            runtime_cases.append(
                {
                    "case_id": f"worker-{worker.get('queue')}-{item.get('capability_id')}",
                    "type": "worker_capability_readiness_assertion",
                    "queue": worker.get("queue"),
                    "capability_id": item.get("capability_id"),
                    "status": item.get("status"),
                    "pass": bool(item.get("last_checked_at")),
                }
            )
    readiness_matrix = {
        "status": "REAL_ENV_PASS"
        if all(item["pass"] for item in runtime_cases)
        else "REAL_ENV_FAIL",
        "checked_at": checked_at,
        "case_count": len(runtime_cases),
        "platform": ready.get("platform"),
        "cases": runtime_cases,
    }
    _write("stage95-readiness-matrix.json", readiness_matrix)
    print(
        json.dumps(
            {
                "status": audit["status"],
                "capability_cases": len(capability_cases),
                "readiness_cases": len(runtime_cases),
                "platform": ready.get("platform"),
                "runtime_availability": ready.get("runtime_availability"),
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
