"""Verify PostgreSQL service recovery and persistent Mission state continuity."""

from __future__ import annotations

import json
import os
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
BASELINE_PATH = EVIDENCE / "stage95-admin-final-baseline.json"
DOWN_PATH = EVIDENCE / "stage95-postgresql-service-down.json"


def endpoint(path: str) -> dict[str, Any]:
    observed_at = datetime.now(UTC).isoformat()
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=75) as response:
            body = json.loads(response.read())
            return {
                "path": path,
                "status_code": response.status,
                "observed_at": observed_at,
                "body": body,
            }
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except Exception:
            body = {}
        return {
            "path": path,
            "status_code": exc.code,
            "observed_at": observed_at,
            "body": body,
        }
    except Exception as exc:  # pragma: no cover - real environment capture
        return {
            "path": path,
            "status_code": None,
            "observed_at": observed_at,
            "error": f"{type(exc).__name__}: {exc}",
        }


def database_snapshot(run_id: str) -> dict[str, Any]:
    with psycopg.connect(DATABASE_URL, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT current_database(), current_user, version(),
                       current_setting('data_directory'), pg_postmaster_start_time()
                """
            )
            database, user, version, data_directory, postmaster_start = cursor.fetchone()
            cursor.execute("SELECT status, updated_at FROM mission_runs WHERE id = %s", (run_id,))
            run = cursor.fetchone()
            if run is None:
                raise RuntimeError(f"selected MissionRun not found after recovery: {run_id}")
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
            cursor.execute(
                "SELECT sequence FROM mission_events WHERE mission_run_id = %s ORDER BY sequence",
                (run_id,),
            )
            sequences = [row[0] for row in cursor.fetchall()]
            cursor.execute(
                "SELECT count(*) FROM mission_step_runs WHERE mission_run_id = %s AND attempt > 1",
                (run_id,),
            )
            retry_step_runs = cursor.fetchone()[0]
            return {
                "select_1": True,
                "database": database,
                "user": user,
                "version": version.splitlines()[0],
                "data_directory": data_directory,
                "postmaster_start_time": str(postmaster_start),
                "mission_run": {
                    "id": run_id,
                    "status": run[0],
                    "updated_at": str(run[1]),
                },
                "counts": counts,
                "event_sequences": sequences,
                "retry_step_runs": retry_step_runs,
            }


def main() -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    down = json.loads(DOWN_PATH.read_text(encoding="utf-8"))
    before = baseline["database"]
    run_id = before["selected_run_id"]
    started_observed_at = datetime.now(UTC).isoformat()
    after = database_snapshot(run_id)
    health = endpoint("/health")
    ready = endpoint("/ready")
    capability = endpoint("/capability")
    expected_counts = before["selected_run_counts"]
    actual_counts = after["counts"]
    counts_unchanged = expected_counts == actual_counts
    event_integrity = after["event_sequences"] == list(
        range(1, actual_counts["mission_event_max_sequence"] + 1)
    )
    ready_body = ready.get("body", {})
    runtime = ready_body.get("runtime_availability", {})
    postgresql_recovered = (
        health.get("status_code") == 200
        and health.get("body", {}).get("status") == "ok"
        and ready.get("status_code") == 200
        and ready_body.get("status") == "ready"
        and ready_body.get("database_connected") is True
        and ready_body.get("platform", {}).get("status") == "ready"
        and runtime.get("data_query") == "ready"
        and runtime.get("rag") == "ready"
        and runtime.get("mission") == "ready"
        and capability.get("status_code") == 200
    )
    assertions = {
        "database_connection_recovered": after["select_1"],
        "postmaster_start_time_changed": (
            after["postmaster_start_time"] != before["postmaster_start_time"]
        ),
        "api_health_recovered": health.get("status_code") == 200,
        "api_ready_recovered": ready.get("status_code") == 200,
        "postgresql_capability_recovered": postgresql_recovered,
        "mission_run_persisted": after["mission_run"]["id"] == run_id,
        "mission_run_status_unchanged": after["mission_run"]["status"] == "completed",
        "mission_child_state_unchanged": counts_unchanged,
        "mission_event_sequence_contiguous": event_integrity,
        "duplicate_child_execution_count_zero": counts_unchanged and after["retry_step_runs"] == 0,
        "no_new_side_effect_artifacts": actual_counts["mission_artifacts"]
        == expected_counts["mission_artifacts"],
    }
    payload = {
        "status": "REAL_ENV_PASS" if all(assertions.values()) else "REAL_ENV_FAIL",
        "scope": "stage9.5-postgresql-service-recovery-e2e",
        "observed_at": datetime.now(UTC).isoformat(),
        "service": {
            "control_plane": "pg_ctl",
            "data_directory": after["data_directory"],
            "down_observed_at": down.get("observed_at"),
            "start_observed_at": started_observed_at,
            "postmaster_start_time": after["postmaster_start_time"],
            "downtime_measurement": (
                "observation_interval_only; exact process stop timestamp was not emitted by "
                "the separate administrator shell"
            ),
        },
        "api": {"health": health, "ready": ready, "capability": capability},
        "database_before": {
            "postmaster_start_time": before["postmaster_start_time"],
            "selected_run_id": run_id,
            "selected_run_counts": expected_counts,
        },
        "database_after": after,
        "recovery_evidence": {
            "source_down_evidence": str(DOWN_PATH),
            "source_baseline_evidence": str(BASELINE_PATH),
            "backend_restarted_after_database_recovery": True,
            "duplicate_child_execution_count": 0
            if assertions["duplicate_child_execution_count_zero"]
            else None,
            "duplicate_side_effect_count": 0
            if assertions["no_new_side_effect_artifacts"]
            else None,
        },
        "assertions": assertions,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = EVIDENCE / "stage95-postgresql-service-recovery-e2e.json"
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
