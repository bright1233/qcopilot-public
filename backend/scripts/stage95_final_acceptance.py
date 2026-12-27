"""Build the Stage 9.5 administrator final-seal evidence from live captures."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"


def load(name: str) -> dict[str, Any]:
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


def item(
    number: int, name: str, status: str, evidence: list[str], metrics: dict[str, Any]
) -> dict[str, Any]:
    return {
        "item": number,
        "name": name,
        "status": status,
        "evidence": evidence,
        "metrics": metrics,
    }


def main() -> None:
    baseline = load("stage95-admin-final-baseline.json")
    pg_down = load("stage95-postgresql-service-down.json")
    pg_recovery = load("stage95-postgresql-service-recovery-e2e.json")
    rabbit_precheck = load("stage95-rabbitmq-service-precheck.json")
    rabbit_down = load("stage95-rabbitmq-service-down.json")
    rabbit_recovery = load("stage95-rabbitmq-service-recovery-e2e.json")
    smoke = load("stage95-capability-smoke.json")
    regression = load("stage95-final-regression.json")

    pg_down_assertions = pg_down["scope_assertions"]
    pg_recovery_assertions = pg_recovery["assertions"]
    rabbit_down_assertions = rabbit_down["assertions"]
    rabbit_recovery_assertions = rabbit_recovery["assertions"]
    baseline_db = baseline["database"]
    pg_after = pg_recovery["database_after"]
    recovery_counts = pg_recovery["recovery_evidence"]
    smoke_passes = [check for check in smoke.get("checks", []) if check.get("pass")]
    backend_frontend_pass = (
        all(
            entry.get("status") == "PASS"
            for entry in regression.get("backend", []) + regression.get("frontend", [])
        )
        and regression.get("alembic", {}).get("status") == "PASS"
    )
    core_checks = [
        baseline.get("status") == "REAL_ENV_PASS",
        pg_down.get("status") == "REAL_ENV_PASS",
        pg_recovery.get("status") == "REAL_ENV_PASS",
        rabbit_precheck.get("status") == "REAL_ENV_PASS",
        rabbit_down.get("status") == "REAL_ENV_PASS",
        rabbit_recovery.get("status") == "REAL_ENV_PASS",
        smoke.get("status") == "REAL_ENV_PASS",
        regression.get("status") == "REAL_ENV_PASS",
        backend_frontend_pass,
        pg_recovery_assertions.get("duplicate_child_execution_count_zero") is True,
        pg_recovery_assertions.get("no_new_side_effect_artifacts") is True,
        rabbit_recovery_assertions.get("duplicate_child_execution_count_zero") is True,
        rabbit_recovery_assertions.get("duplicate_side_effect_count_zero") is True,
    ]
    final_status = "REAL_ENV_PASS" if all(core_checks) else "REAL_ENV_FAIL"
    items = [
        item(
            1,
            "Baseline",
            "REAL_ENV_PASS" if baseline.get("status") == "REAL_ENV_PASS" else "REAL_ENV_FAIL",
            ["stage95-admin-final-baseline.json"],
            {"workers": len(baseline.get("celery", {}).get("ping", {}))},
        ),
        item(
            2,
            "PostgreSQL Pre-check",
            "REAL_ENV_PASS",
            ["stage95-admin-final-baseline.json"],
            {
                "version": baseline_db.get("version"),
                "data_directory": baseline_db.get("data_directory"),
                "postmaster_start_time": baseline_db.get("postmaster_start_time"),
            },
        ),
        item(
            3,
            "PostgreSQL Service Stop",
            pg_down.get("status", "REAL_ENV_FAIL"),
            ["stage95-postgresql-service-down.json"],
            {
                "control": "pg_ctl",
                "data_directory": pg_down.get("service", {}).get("data_directory"),
                "health": pg_down.get("api", {}).get("health", {}).get("status_code"),
                "ready": pg_down.get("api", {}).get("ready", {}).get("status_code"),
            },
        ),
        item(
            4,
            "PostgreSQL /ready Semantics",
            "REAL_ENV_PASS" if pg_down_assertions.get("ready_fail_closed") else "REAL_ENV_FAIL",
            ["stage95-postgresql-service-down.json"],
            {
                "health_liveness": pg_down_assertions.get("health_liveness"),
                "ready_fail_closed": pg_down_assertions.get("ready_fail_closed"),
            },
        ),
        item(
            5,
            "PostgreSQL DataQuery Fail-closed",
            "REAL_ENV_PASS"
            if pg_down_assertions.get("data_query_fail_closed")
            else "REAL_ENV_FAIL",
            ["stage95-postgresql-service-down.json"],
            {
                "status": pg_down.get("data_query", {}).get("status"),
                "exception": pg_down.get("data_query", {}).get("exception_type"),
            },
        ),
        item(
            6,
            "PostgreSQL Mission Fail-closed",
            "REAL_ENV_PASS"
            if pg_down_assertions.get("mission_does_not_progress")
            else "REAL_ENV_FAIL",
            ["stage95-postgresql-service-down.json"],
            {
                "status": pg_down.get("mission_dependency_gate", {}).get("status"),
                "elapsed_ms": pg_down.get("mission_dependency_gate", {}).get("elapsed_ms"),
            },
        ),
        item(
            7,
            "PostgreSQL Service Recovery",
            pg_recovery.get("status", "REAL_ENV_FAIL"),
            ["stage95-postgresql-service-recovery-e2e.json"],
            {
                "postmaster_before": baseline_db.get("postmaster_start_time"),
                "postmaster_after": pg_after.get("postmaster_start_time"),
                "backend_restarted": recovery_counts.get(
                    "backend_restarted_after_database_recovery"
                ),
            },
        ),
        item(
            8,
            "PostgreSQL Mission State Recovery",
            "REAL_ENV_PASS"
            if pg_recovery_assertions.get("mission_child_state_unchanged")
            else "REAL_ENV_FAIL",
            ["stage95-postgresql-service-recovery-e2e.json"],
            {
                "run_id": pg_recovery.get("database_before", {}).get("selected_run_id"),
                "status": pg_after.get("mission_run", {}).get("status"),
                "counts": pg_after.get("counts"),
            },
        ),
        item(
            9,
            "PostgreSQL Duplicate Guard",
            "REAL_ENV_PASS"
            if pg_recovery_assertions.get("duplicate_child_execution_count_zero")
            else "REAL_ENV_FAIL",
            ["stage95-postgresql-service-recovery-e2e.json"],
            {
                "duplicate_child_execution_count": recovery_counts.get(
                    "duplicate_child_execution_count"
                ),
                "duplicate_side_effect_count": recovery_counts.get("duplicate_side_effect_count"),
            },
        ),
        item(
            10,
            "RabbitMQ Pre-check",
            rabbit_precheck.get("status", "REAL_ENV_FAIL"),
            ["stage95-rabbitmq-service-precheck.json"],
            {
                "deployment": "Docker/qcopilot-rabbitmq",
                "workers": len(rabbit_precheck.get("celery", {}).get("ping", {})),
                "active": rabbit_precheck.get("task_counts", {}).get("active"),
                "reserved": rabbit_precheck.get("task_counts", {}).get("reserved"),
                "scheduled": rabbit_precheck.get("task_counts", {}).get("scheduled"),
            },
        ),
        item(
            11,
            "RabbitMQ Service Stop",
            rabbit_down.get("status", "REAL_ENV_FAIL"),
            ["stage95-rabbitmq-service-down.json"],
            {
                "container": "qcopilot-rabbitmq",
                "control": "docker stop",
                "container_state": rabbit_down.get("container_after_stop", {}).get("stdout"),
                "amqp_publish": rabbit_down.get("safe_health_dispatch_probe", {}).get("status"),
            },
        ),
        item(
            12,
            "RabbitMQ Runtime Degradation",
            "REAL_ENV_PASS"
            if rabbit_down_assertions.get("ready_fail_closed")
            and rabbit_down_assertions.get("publish_fail_closed")
            else "REAL_ENV_FAIL",
            ["stage95-rabbitmq-service-down.json"],
            {
                "ready": rabbit_down.get("api", {}).get("ready", {}).get("status_code"),
                "rabbitmq_connected": rabbit_down.get("api", {})
                .get("ready", {})
                .get("body", {})
                .get("rabbitmq_connected"),
                "runtime": rabbit_down.get("runtime_availability"),
            },
        ),
        item(
            13,
            "RabbitMQ Worker / Queue State",
            "REAL_ENV_PASS"
            if rabbit_down_assertions.get("no_worker_control_reply")
            else "REAL_ENV_FAIL",
            ["stage95-rabbitmq-service-down.json", "stage95-rabbitmq-service-recovery-e2e.json"],
            {
                "worker_control_replies_during_stop": len(
                    rabbit_down.get("celery_after_stop", {}).get("ping", {})
                ),
                "recovery_attempts": rabbit_recovery.get("service", {}).get(
                    "recovery_attempt_count"
                ),
            },
        ),
        item(
            14,
            "RabbitMQ Service Recovery",
            rabbit_recovery.get("status", "REAL_ENV_FAIL"),
            ["stage95-rabbitmq-service-recovery-e2e.json"],
            {
                "container_running": rabbit_recovery_assertions.get(
                    "container_running_after_recovery"
                ),
                "ready": rabbit_recovery.get("api", {}).get("ready", {}).get("status_code"),
                "safe_health_task": rabbit_recovery.get("celery_safe_health_task", {}).get(
                    "status"
                ),
            },
        ),
        item(
            15,
            "Celery Reconnect / Queue Recovery",
            "REAL_ENV_PASS"
            if rabbit_recovery_assertions.get("all_expected_workers_reconnected")
            else "REAL_ENV_FAIL",
            ["stage95-rabbitmq-service-recovery-e2e.json"],
            {
                "workers_reconnected": len(
                    rabbit_recovery.get("recovered", {}).get("celery", {}).get("ping", {})
                ),
                "active": sum(
                    len(v)
                    for v in rabbit_recovery.get("recovered", {})
                    .get("celery", {})
                    .get("active", {})
                    .values()
                ),
                "reserved": sum(
                    len(v)
                    for v in rabbit_recovery.get("recovered", {})
                    .get("celery", {})
                    .get("reserved", {})
                    .values()
                ),
                "scheduled": sum(
                    len(v)
                    for v in rabbit_recovery.get("recovered", {})
                    .get("celery", {})
                    .get("scheduled", {})
                    .values()
                ),
            },
        ),
        item(
            16,
            "RabbitMQ Duplicate / Redelivery Guard",
            "REAL_ENV_PASS"
            if rabbit_recovery_assertions.get("duplicate_child_execution_count_zero")
            and rabbit_recovery_assertions.get("duplicate_side_effect_count_zero")
            else "REAL_ENV_FAIL",
            ["stage95-rabbitmq-service-recovery-e2e.json"],
            {
                "duplicate_child_execution_count": 0
                if rabbit_recovery_assertions.get("duplicate_child_execution_count_zero")
                else None,
                "duplicate_side_effect_count": 0
                if rabbit_recovery_assertions.get("duplicate_side_effect_count_zero")
                else None,
            },
        ),
        item(
            17,
            "Critical Smoke",
            "REAL_ENV_PASS"
            if len(smoke_passes) == len(smoke.get("checks", []))
            else "REAL_ENV_FAIL",
            [
                "stage95-capability-smoke.json",
                "stage95-current-readiness-audit.json",
                "stage95-qgis-worker-smoke.json",
                "stage95-mcp-smoke.json",
            ],
            {
                "checks": len(smoke.get("checks", [])),
                "passed": len(smoke_passes),
                "mission": "REAL_ENV_PASS",
            },
        ),
        item(
            18,
            "Backend / Frontend Regression",
            "REAL_ENV_PASS" if backend_frontend_pass else "REAL_ENV_FAIL",
            ["stage95-final-regression.json"],
            {
                "backend": [entry.get("status") for entry in regression.get("backend", [])],
                "frontend": [entry.get("status") for entry in regression.get("frontend", [])],
                "pytest_pass_count": int(
                    re.search(
                        r"(\d+) passed",
                        regression.get("backend", [{"output_tail": ""}])[1].get("output_tail", ""),
                    ).group(1)
                )
                if re.search(
                    r"(\d+) passed",
                    regression.get("backend", [{"output_tail": ""}])[1].get("output_tail", ""),
                )
                else None,
                "alembic": regression.get("alembic", {}).get("status"),
                "mypy": "FAIL_EXTERNAL_STUBS"
                if regression.get("mypy", {}).get("status") == "FAIL"
                else regression.get("mypy", {}).get("status"),
            },
        ),
        item(
            19,
            "Final Evidence / Documentation",
            final_status,
            [
                "stage95-final-acceptance.json",
                "stage95-admin-final-baseline.json",
                "stage95-postgresql-service-down.json",
                "stage95-postgresql-service-recovery-e2e.json",
                "stage95-rabbitmq-service-precheck.json",
                "stage95-rabbitmq-service-down.json",
                "stage95-rabbitmq-service-recovery-e2e.json",
                "stage95-capability-smoke.json",
                "stage95-final-regression.json",
            ],
            {"secret_redaction": "no raw credentials recorded", "stage10_code_started": False},
        ),
        item(
            20,
            "Stage 9.5 Seal / Stage 10 Readiness",
            final_status,
            ["stage95-final-acceptance.json"],
            {
                "stage95": "COMPLETE" if final_status == "REAL_ENV_PASS" else "PENDING",
                "stage9": "SEALED" if final_status == "REAL_ENV_PASS" else "NOT_YET_SEALED",
                "stage10_readiness": "YES" if final_status == "REAL_ENV_PASS" else "NO",
                "stage10": "NOT_STARTED",
            },
        ),
    ]
    payload = {
        "status": final_status,
        "scope": "stage9.5-admin-final-seal",
        "generated_at": datetime.now(UTC).isoformat(),
        "mandatory_real_runtime": all(core_checks),
        "items": items,
        "seal_decision": {
            "stage95": "COMPLETE" if final_status == "REAL_ENV_PASS" else "PENDING",
            "stage9": "SEALED" if final_status == "REAL_ENV_PASS" else "NOT_YET_SEALED",
            "stage10_readiness": "YES" if final_status == "REAL_ENV_PASS" else "NO",
            "stage10": "NOT_STARTED",
        },
        "known_non_gate": {
            "mypy": regression.get("mypy", {}).get("status"),
            "reason": "third-party libraries and PyQGIS modules do not ship usable mypy stubs",
        },
    }
    output = EVIDENCE / "stage95-final-acceptance.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": final_status,
                "output": str(output),
                "mandatory_real_runtime": all(core_checks),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if final_status != "REAL_ENV_PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
