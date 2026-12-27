"""Restart the real RabbitMQ container and verify Celery/runtime recovery."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002")
DATABASE_URL = os.environ["DATABASE_URL"].replace("+psycopg", "")
sys.path.insert(0, str(ROOT / "backend"))
from app.workflow.celery_app import celery_app  # noqa: E402


def command(command: list[str], timeout: int = 30) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
        return {
            "command": command,
            "exit_code": result.returncode,
            "stdout": result.stdout[-4000:],
            "stderr": result.stderr[-4000:],
        }
    except Exception as exc:  # pragma: no cover - real environment capture
        return {"command": command, "error": f"{type(exc).__name__}: {exc}"}


def endpoint(path: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=90) as response:
            return {"status_code": response.status, "body": json.loads(response.read())}
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except Exception:
            body = {}
        return {"status_code": exc.code, "body": body}
    except Exception as exc:  # pragma: no cover - real environment capture
        return {"status_code": None, "error": f"{type(exc).__name__}: {exc}"}


def celery_snapshot() -> dict[str, Any]:
    try:
        inspector = celery_app.control.inspect(timeout=5)
        return {
            "ping": inspector.ping() or {},
            "active": inspector.active() or {},
            "reserved": inspector.reserved() or {},
            "scheduled": inspector.scheduled() or {},
        }
    except Exception as exc:  # pragma: no cover - real environment capture
        return {"error": f"{type(exc).__name__}: {exc}"}


def task_count(snapshot: dict[str, Any], key: str) -> int:
    return sum(len(tasks) for tasks in snapshot.get(key, {}).values())


def database_state(run_id: str) -> dict[str, Any]:
    with psycopg.connect(DATABASE_URL, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT status, updated_at FROM mission_runs WHERE id = %s", (run_id,))
            run = cursor.fetchone()
            if run is None:
                raise RuntimeError(f"MissionRun disappeared during RabbitMQ recovery: {run_id}")
            counts: dict[str, int] = {}
            for table in (
                "mission_step_runs",
                "mission_delegations",
                "mission_context_items",
                "mission_evidence",
                "mission_decisions",
                "mission_conflicts",
                "mission_artifacts",
                "mission_events",
                "mission_audit_events",
            ):
                cursor.execute(f"SELECT count(*) FROM {table} WHERE mission_run_id = %s", (run_id,))
                counts[table] = cursor.fetchone()[0]
            cursor.execute(
                "SELECT coalesce(max(sequence), 0) FROM mission_events WHERE mission_run_id = %s",
                (run_id,),
            )
            counts["mission_event_max_sequence"] = cursor.fetchone()[0]
            return {"status": run[0], "updated_at": str(run[1]), "counts": counts}


def run_safe_health_task() -> dict[str, Any]:
    """Exercise the recovered broker with a real read-only Worker task."""
    try:
        celery_app.conf.update(broker_connection_timeout=5)
        result = celery_app.send_task("qcopilot.workflow.health", queue="gis.default")
        value = result.get(timeout=30, disable_sync_subtasks=False)
        return {"status": "REAL_ENV_PASS", "task_id": result.id, "result": value}
    except Exception as exc:  # pragma: no cover - real environment capture
        return {
            "status": "REAL_ENV_FAIL",
            "exception_type": type(exc).__name__,
            "message": str(exc),
        }


def main() -> None:
    down = json.loads((EVIDENCE / "stage95-rabbitmq-service-down.json").read_text(encoding="utf-8"))
    baseline = json.loads(
        (EVIDENCE / "stage95-admin-final-baseline.json").read_text(encoding="utf-8")
    )
    run_id = baseline["database"]["selected_run_id"]
    expected_counts = baseline["database"]["selected_run_counts"]
    restart_observed_at = datetime.now(UTC).isoformat()
    start = command(["docker", "start", "qcopilot-rabbitmq"], timeout=60)
    attempts: list[dict[str, Any]] = []
    recovered: dict[str, Any] | None = None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        docker = command(
            [
                "docker",
                "inspect",
                "qcopilot-rabbitmq",
                "--format",
                "{{.Name}}|{{.Config.Image}}|{{.State.Status}}|{{.State.Running}}|{{.State.StartedAt}}",
            ]
        )
        celery = celery_snapshot()
        ready = endpoint("/ready")
        attempts.append(
            {
                "observed_at": datetime.now(UTC).isoformat(),
                "docker": docker,
                "workers": list(celery.get("ping", {}).keys()),
                "ready_status_code": ready.get("status_code"),
                "ready_status": ready.get("body", {}).get("status"),
                "rabbitmq_connected": ready.get("body", {}).get("rabbitmq_connected"),
            }
        )
        body = ready.get("body", {})
        runtime = body.get("runtime_availability", {})
        if (
            "|running|true|" in docker.get("stdout", "")
            and len(celery.get("ping", {})) >= 5
            and ready.get("status_code") == 200
            and body.get("status") == "ready"
            and body.get("rabbitmq_connected") is True
            and body.get("celery_worker_ready") is True
            and all(runtime.get(key) == "ready" for key in ("workflow", "report", "mcp", "mission"))
        ):
            recovered = {"docker": docker, "celery": celery, "ready": ready}
            break
        time.sleep(3)
    if recovered is None:
        recovered = {"timeout": True, "last_attempt": attempts[-1] if attempts else None}
    listener = command(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "Get-NetTCPConnection -LocalPort 5672 -ErrorAction SilentlyContinue | "
            "Select-Object LocalAddress,LocalPort,State,OwningProcess | ConvertTo-Json -Compress",
        ]
    )
    health = endpoint("/health")
    capability = endpoint("/capability")
    safe_task = run_safe_health_task()
    after_db = database_state(run_id)
    recovered_celery = recovered.get("celery", {})
    ready = recovered.get("ready", {})
    body = ready.get("body", {}) if isinstance(ready, dict) else {}
    expected_worker_names = set(baseline["api"]["ready"]["body"]["worker_names"])
    actual_worker_names = set(recovered_celery.get("ping", {}).keys())
    assertions = {
        "docker_start_succeeded": start.get("exit_code") == 0,
        "container_running_after_recovery": "|running|true|"
        in recovered.get("docker", {}).get("stdout", ""),
        "broker_listener_recovered": listener.get("stdout", "").strip() not in {"", "null"},
        "all_expected_workers_reconnected": expected_worker_names.issubset(actual_worker_names),
        "active_tasks_empty_after_recovery": task_count(recovered_celery, "active") == 0,
        "reserved_tasks_empty_after_recovery": task_count(recovered_celery, "reserved") == 0,
        "scheduled_tasks_empty_after_recovery": task_count(recovered_celery, "scheduled") == 0,
        "backend_health_recovered": health.get("status_code") == 200,
        "backend_ready_recovered": ready.get("status_code") == 200
        and body.get("status") == "ready",
        "rabbitmq_connected_after_recovery": body.get("rabbitmq_connected") is True,
        "celery_route_recovered": body.get("celery_worker_ready") is True,
        "safe_worker_task_completed": safe_task.get("status") == "REAL_ENV_PASS",
        "mission_state_unchanged": after_db["status"] == "completed"
        and after_db["counts"] == expected_counts,
        "duplicate_child_execution_count_zero": after_db["counts"] == expected_counts,
        "duplicate_side_effect_count_zero": after_db["counts"]["mission_artifacts"]
        == expected_counts["mission_artifacts"],
    }
    payload = {
        "status": "REAL_ENV_PASS" if all(assertions.values()) else "REAL_ENV_FAIL",
        "scope": "stage9.5-rabbitmq-service-recovery-e2e",
        "observed_at": datetime.now(UTC).isoformat(),
        "service": {
            "control_plane": "Docker",
            "container": "qcopilot-rabbitmq",
            "restart_observed_at": restart_observed_at,
            "recovery_attempt_count": len(attempts),
            "recovery_observation": attempts,
            "source_down_evidence": str(EVIDENCE / "stage95-rabbitmq-service-down.json"),
            "down_observed_at": down.get("observed_at"),
        },
        "start": start,
        "recovered": recovered,
        "listener_after_recovery": listener,
        "api": {"health": health, "ready": ready, "capability": capability},
        "celery_safe_health_task": safe_task,
        "mission_state_after_recovery": after_db,
        "assertions": assertions,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = EVIDENCE / "stage95-rabbitmq-service-recovery-e2e.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"status": payload["status"], "output": str(output), "assertions": assertions},
            ensure_ascii=False,
            indent=2,
        )
    )
    if payload["status"] != "REAL_ENV_PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
