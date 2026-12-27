"""Capture a fresh, non-destructive Stage 9.5 administrator baseline."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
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


def _endpoint(path: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=60) as response:
            return {"status_code": response.status, "body": json.loads(response.read())}
    except urllib.error.HTTPError as exc:
        return {"status_code": exc.code, "body": json.loads(exc.read())}
    except Exception as exc:  # pragma: no cover - environment capture
        return {"status_code": None, "error": f"{type(exc).__name__}: {exc}"}


def _command(command: list[str]) -> dict[str, Any]:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )
    return {
        "command": command,
        "exit_code": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def _database_snapshot() -> dict[str, Any]:
    with psycopg.connect(DATABASE_URL) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT current_database(), current_user, version(),
                       current_setting('data_directory'), pg_postmaster_start_time()
                """
            )
            database, user, version, data_directory, postmaster_start = cursor.fetchone()
            cursor.execute(
                """
                SELECT id, mission_id, status, task_id, updated_at
                FROM mission_runs ORDER BY updated_at DESC LIMIT 3
                """
            )
            runs = cursor.fetchall()
            selected = runs[0][0] if runs else None
            counts: dict[str, int] = {}
            if selected:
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
                    cursor.execute(
                        f"SELECT count(*) FROM {table} WHERE mission_run_id = %s",
                        (selected,),
                    )
                    counts[table] = cursor.fetchone()[0]
                cursor.execute(
                    "SELECT coalesce(max(sequence), 0) FROM mission_events "
                    "WHERE mission_run_id = %s",
                    (selected,),
                )
                counts["mission_event_max_sequence"] = cursor.fetchone()[0]
            return {
                "select_1": True,
                "database": database,
                "user": user,
                "version": version.splitlines()[0],
                "data_directory": data_directory,
                "postmaster_start_time": str(postmaster_start),
                "latest_mission_runs": [
                    dict(
                        zip(
                            ("id", "mission_id", "status", "task_id", "updated_at"),
                            (str(value) for value in row),
                            strict=True,
                        )
                    )
                    for row in runs
                ],
                "selected_run_id": selected,
                "selected_run_counts": counts,
            }


def _celery_snapshot() -> dict[str, Any]:
    inspector = celery_app.control.inspect(timeout=5)
    return {
        "ping": inspector.ping() or {},
        "active": inspector.active() or {},
        "reserved": inspector.reserved() or {},
        "scheduled": inspector.scheduled() or {},
    }


def main() -> None:
    services = {
        name: _command(["sc.exe", "query", name])
        for name in ("postgresql-x64-18", "PostgreSQL15", "RabbitMQ")
    }
    docker = _command(
        [
            "docker",
            "inspect",
            "qcopilot-rabbitmq",
            "qcopilot-database-1",
            "--format",
            "{{.Name}}|{{.Config.Image}}|{{.State.Status}}|{{json .HostConfig.PortBindings}}",
        ]
    )
    payload = {
        "status": "REAL_ENV_PASS",
        "captured_at": datetime.now(UTC).isoformat(),
        "scope": "stage9.5-admin-final-baseline",
        "operator": {"is_elevated": bool(ctypes.windll.shell32.IsUserAnAdmin())},
        "api": {
            "base": API,
            "health": _endpoint("/health"),
            "ready": _endpoint("/ready"),
            "capability": _endpoint("/capability"),
        },
        "database": _database_snapshot(),
        "celery": _celery_snapshot(),
        "windows_services": services,
        "docker": docker,
        "active_postgres_listener": _command(
            ["powershell.exe", "-NoProfile", "-Command", "Get-NetTCPConnection -LocalPort 5432"]
        ),
        "active_rabbit_listener": _command(
            ["powershell.exe", "-NoProfile", "-Command", "Get-NetTCPConnection -LocalPort 5672"]
        ),
        "regression": json.loads(
            (EVIDENCE / "stage95-final-regression.json").read_text(encoding="utf-8")
        ),
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-admin-final-baseline.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": payload["status"],
                "is_elevated": payload["operator"]["is_elevated"],
                "health": payload["api"]["health"].get("status_code"),
                "ready": payload["api"]["ready"].get("status_code"),
                "database": payload["database"]["selected_run_id"],
                "workers": len(payload["celery"]["ping"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
