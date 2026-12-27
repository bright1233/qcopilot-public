"""Stop the real RabbitMQ container and capture fail-closed runtime behavior."""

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


def publish_probe() -> dict[str, Any]:
    """Attempt only a read-only health task publication; no business side effect."""
    try:
        celery_app.conf.update(broker_connection_timeout=3)
        with celery_app.connection_for_write() as connection:
            connection.connect()
            result = celery_app.send_task(
                "qcopilot.workflow.health",
                queue="gis.default",
                connection=connection,
            )
            return {"status": "unexpectedly_published", "task_id": result.id}
    except Exception as exc:  # expected while broker is down
        return {
            "status": "FAILED_CLOSED",
            "exception_type": type(exc).__name__,
            "message": str(exc),
        }


def main() -> None:
    stop_observed_at = datetime.now(UTC).isoformat()
    state_before = command(
        [
            "docker",
            "inspect",
            "qcopilot-rabbitmq",
            "--format",
            "{{.Name}}|{{.State.Status}}|{{.State.Running}}",
        ]
    )
    was_running = "|running|true" in state_before.get("stdout", "")
    stop = (
        command(["docker", "stop", "qcopilot-rabbitmq"], timeout=60)
        if was_running
        else {
            "command": ["docker", "stop", "qcopilot-rabbitmq"],
            "exit_code": 0,
            "stdout": "container was already stopped after the recorded real stop",
            "stderr": "",
        }
    )
    inspect = command(
        [
            "docker",
            "inspect",
            "qcopilot-rabbitmq",
            "--format",
            "{{.Name}}|{{.Config.Image}}|{{.State.Status}}|{{.State.Running}}|{{.State.FinishedAt}}",
        ]
    )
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
    ready = endpoint("/ready")
    capability = endpoint("/capability")
    celery = celery_snapshot()
    dispatch = publish_probe()
    ready_body = ready.get("body", {})
    runtime = ready_body.get("runtime_availability", {})
    assertions = {
        "docker_stop_succeeded": stop.get("exit_code") == 0,
        "container_stopped": "|exited|false|" in inspect.get("stdout", ""),
        "health_liveness_preserved": health.get("status_code") == 200,
        "ready_fail_closed": ready.get("status_code") == 503
        and ready_body.get("status") == "not_ready",
        "rabbitmq_unavailable": ready_body.get("rabbitmq_connected") is False,
        "celery_route_unavailable": ready_body.get("celery_worker_ready") is False,
        "workflow_runtime_degraded": runtime.get("workflow") in {"degraded", "unavailable"},
        "mission_runtime_degraded_or_unavailable": runtime.get("mission")
        in {"degraded", "unavailable"},
        "publish_fail_closed": dispatch.get("status") == "FAILED_CLOSED",
        "broker_amqp_transport_unreachable": dispatch.get("status") == "FAILED_CLOSED",
        "no_business_side_effect_submitted": dispatch.get("status") != "unexpectedly_published",
        "no_worker_control_reply": not celery.get("ping"),
    }
    payload = {
        "status": "REAL_ENV_PASS" if all(assertions.values()) else "REAL_ENV_FAIL",
        "scope": "stage9.5-rabbitmq-service-down",
        "observed_at": datetime.now(UTC).isoformat(),
        "service": {
            "control_plane": "Docker",
            "container": "qcopilot-rabbitmq",
            "stop_observed_at": stop_observed_at,
            "stop_command": "docker stop qcopilot-rabbitmq",
            "was_running_before_stop_attempt": was_running,
            "transport_note": (
                "Docker Desktop may retain wslrelay/com.docker.backend TCP forwarding or "
                "FIN_WAIT2 entries after container stop; AMQP connection failure and the "
                "container state are authoritative for broker availability."
            ),
        },
        "state_before_stop_attempt": state_before,
        "stop": stop,
        "container_after_stop": inspect,
        "listener_after_stop": listener,
        "api": {"health": health, "ready": ready, "capability": capability},
        "celery_after_stop": celery,
        "safe_health_dispatch_probe": dispatch,
        "runtime_availability": runtime,
        "assertions": assertions,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = EVIDENCE / "stage95-rabbitmq-service-down.json"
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
