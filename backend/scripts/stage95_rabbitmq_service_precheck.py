"""Capture the real RabbitMQ deployment pre-check before service-level stop."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002")
sys.path.insert(0, str(ROOT / "backend"))
from app.workflow.celery_app import celery_app  # noqa: E402


def command(command: list[str], timeout: int = 30) -> dict[str, Any]:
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
    inspector = celery_app.control.inspect(timeout=5)
    return {
        "ping": inspector.ping() or {},
        "active": inspector.active() or {},
        "reserved": inspector.reserved() or {},
        "scheduled": inspector.scheduled() or {},
    }


def task_count(snapshot: dict[str, Any], key: str) -> int:
    return sum(len(tasks) for tasks in snapshot.get(key, {}).values())


def main() -> None:
    docker = command(
        [
            "docker",
            "inspect",
            "qcopilot-rabbitmq",
            "--format",
            (
                "{{.Name}}|{{.Config.Image}}|{{.State.Status}}|{{.State.Running}}|"
                "{{.State.StartedAt}}|{{json .HostConfig.PortBindings}}"
            ),
        ]
    )
    listeners = command(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "Get-NetTCPConnection -LocalPort 5672 -ErrorAction SilentlyContinue | "
            "Select-Object LocalAddress,LocalPort,State,OwningProcess | ConvertTo-Json -Compress",
        ]
    )
    celery = celery_snapshot()
    health = endpoint("/health")
    ready = endpoint("/ready")
    assertions = {
        "real_container_running": "|running|true|" in docker.get("stdout", ""),
        "broker_listener_observed": listeners.get("stdout", "").strip() not in {"", "null"},
        "all_expected_workers_respond": len(celery["ping"]) >= 5,
        "active_tasks_empty": task_count(celery, "active") == 0,
        "reserved_tasks_empty": task_count(celery, "reserved") == 0,
        "scheduled_tasks_empty": task_count(celery, "scheduled") == 0,
        "backend_liveness": health.get("status_code") == 200,
        "backend_ready": ready.get("status_code") == 200
        and ready.get("body", {}).get("status") == "ready",
        "postgres_route_ready": ready.get("body", {}).get("workflow_repository") == "postgres",
        "celery_route_ready": ready.get("body", {}).get("workflow_executor") == "celery",
    }
    payload = {
        "status": "REAL_ENV_PASS" if all(assertions.values()) else "REAL_ENV_FAIL",
        "scope": "stage9.5-rabbitmq-service-precheck",
        "observed_at": datetime.now(UTC).isoformat(),
        "deployment": {
            "control_plane": "Docker",
            "container": "qcopilot-rabbitmq",
            "windows_service_present": False,
            "service_stop_scope": "container-level RabbitMQ deployment",
        },
        "docker_inspect": docker,
        "listener": listeners,
        "celery": celery,
        "api": {"health": health, "ready": ready},
        "task_counts": {
            key: task_count(celery, key) for key in ("active", "reserved", "scheduled")
        },
        "assertions": assertions,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = EVIDENCE / "stage95-rabbitmq-service-precheck.json"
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
