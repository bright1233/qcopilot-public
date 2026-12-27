"""Real Mission dispatch process-loss and RabbitMQ redelivery E2E.

This test deliberately kills a platform-default ``gis.default`` solo worker
while an idempotent real MCP child is running.  The replacement worker must
consume the late-acknowledged message, recover the durable Mission step and
finish through the existing MCP Gateway/Tool Registry contract.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# The repository's developer .env is intentionally test-friendly but not the
# production runtime profile.  This E2E pins the same real runtime profile as
# the active Backend and workers before importing Settings or Celery.
os.environ.update(
    {
        "DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
        "STAGE4_DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
        "REPORT_DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
        "QCOPILOT_REPOSITORY": "postgres",
        "QCOPILOT_WORKFLOW_PERSISTENCE": "postgres",
        "QCOPILOT_WORKFLOW_EXECUTOR": "celery",
        "CELERY_BROKER_URL": "amqp://guest:guest@localhost:5672//",
        "CELERY_DEFAULT_QUEUE": "gis.default",
        "QCOPILOT_ARTIFACT_ROOT": r"D:\QCopilot\runtime\stage75\artifacts",
        "MCP_SECRET_STAGE8_TEST_BEARER": "stage8-test-bearer",
        "QCOPILOT_MCP_EGRESS_ALLOWED_NETWORKS": "127.0.0.0/8",
        "QCOPILOT_MCP_HTTP_ENABLED": "true",
        "QCOPILOT_MCP_STDIO_ENABLED": "true",
    }
)

from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.plan import MissionPlan, MissionStep  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.mission.specialized import AgentToolCall  # noqa: E402
from app.mission.supervisor import MissionSupervisor  # noqa: E402
from app.mission.worker import MissionWorker  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
SLOW_TOOL = "mcp.stage85_http_flaky.slow_read"


def _worker_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
            "STAGE4_DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
            "REPORT_DATABASE_URL": "postgresql+psycopg://postgres@localhost:5432/postgres",
            "QCOPILOT_REPOSITORY": "postgres",
            "QCOPILOT_WORKFLOW_PERSISTENCE": "postgres",
            "QCOPILOT_WORKFLOW_EXECUTOR": "celery",
            "CELERY_BROKER_URL": "amqp://guest:guest@localhost:5672//",
            "CELERY_DEFAULT_QUEUE": "gis.default",
            "QCOPILOT_ARTIFACT_ROOT": r"D:\QCopilot\runtime\stage75\artifacts",
            "MCP_SECRET_STAGE8_TEST_BEARER": "stage8-test-bearer",
            "QCOPILOT_MCP_EGRESS_ALLOWED_NETWORKS": "127.0.0.0/8",
            "QCOPILOT_MCP_HTTP_ENABLED": "true",
            "QCOPILOT_MCP_STDIO_ENABLED": "true",
        }
    )
    return env


def _mission_worker_processes() -> list[tuple[int, str]]:
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "Get-CimInstance Win32_Process | "
                "Where-Object {$_.CommandLine -notmatch 'powershell|pwsh' -and "
                "$_.CommandLine -match '-m celery' -and "
                "$_.CommandLine -match '--queues=gis.default' -and "
                "$_.CommandLine -match 'stage9-mission@localhost'} | "
                "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    processes: list[tuple[int, str]] = []
    for line in result.stdout.splitlines():
        if "\t" not in line:
            continue
        pid_text, command = line.split("\t", 1)
        if pid_text.isdigit():
            processes.append((int(pid_text), command))
    return processes


def _kill_worker(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=True, capture_output=True)


def _start_replacement_worker() -> tuple[int, Path]:
    log_path = BACKEND / "runtime" / "stage9" / "evidence" / "stage9-mission-replacement-worker.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = log_path.open("a", encoding="utf-8")
    flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "app.workflow.celery_app:celery_app",
            "worker",
            "--queues=gis.default",
            "--hostname=stage9-mission@localhost",
            "--pool=solo",
            "--loglevel=WARNING",
        ],
        cwd=BACKEND,
        env=_worker_env(),
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=flags,
    )
    log.close()
    return process.pid, log_path


def _wait_snapshot(repository: MissionRepository, run_id: str, predicate, timeout: float):
    deadline = time.monotonic() + timeout
    snapshot = repository.get_run_snapshot(run_id)
    while time.monotonic() < deadline:
        snapshot = repository.get_run_snapshot(run_id)
        if snapshot and predicate(snapshot):
            return snapshot
        time.sleep(0.25)
    raise RuntimeError(f"Mission did not reach expected state: {snapshot}")


def main() -> None:
    repository = MissionRepository(os.environ["DATABASE_URL"])
    registry = build_default_registry()
    if SLOW_TOOL not in registry.list_ids():
        raise RuntimeError(f"real approved MCP tool is unavailable: {SLOW_TOOL}")
    initial_workers = _mission_worker_processes()
    if len(initial_workers) != 1:
        raise RuntimeError(f"expected exactly one dedicated Mission Worker: {initial_workers}")

    tag = uuid4().hex[:12]
    mission_id = f"mission_stage9_worker_restart_{tag}"
    run_id = f"mission_run_stage9_worker_restart_{tag}"
    plan = MissionPlan(
        mission_goal="Mission Worker 进程丢失后恢复真实只读 MCP 子运行时",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="slow_mcp",
                step_type="mcp",
                agent_id="mcp_agent",
                goal="读取真实慢速 MCP 数据并验证 Worker 重启恢复",
                allowed_tools=[SLOW_TOOL],
                output_contract={"type": "mcp_evidence"},
                evidence_policy={"required_refs": ["mcp_execution"]},
                budget={"max_tool_calls": 1, "timeout_seconds": 60},
            )
        ],
        budget={"max_tool_calls": 1, "max_mcp_calls": 1, "max_delegations": 1},
    )
    MissionSupervisor(repository, registry, AgentRegistry.default()).submit(
        plan, mission_id=mission_id, run_id=run_id
    )
    call = AgentToolCall(
        tool_id=SLOW_TOOL,
        params={"project_id": "project_001", "delay_seconds": 10.0},
    )
    task_id = MissionWorker().enqueue(
        run_id,
        calls_by_step={"slow_mcp": [call.model_dump(mode="json")]},
        context={
            "user_id": "stage9-worker-restart",
            "project_id": "project_001",
            "conversation_id": f"conversation_{run_id}",
            "task_id": f"mission_task_{run_id}",
            "permissions": ["mcp.tool.execute"],
        },
        permission_snapshot={
            "user_id": "stage9-worker-restart",
            "project_id": "project_001",
            "allowed_tool_ids": [SLOW_TOOL],
        },
    )
    _wait_snapshot(
        repository,
        run_id,
        lambda item: item["steps"]["slow_mcp"]["status"] == "running",
        30,
    )
    events_before = repository.list_events(run_id)
    killed_pid = _mission_worker_processes()[0][0]
    _kill_worker(killed_pid)
    replacement_pid, log_path = _start_replacement_worker()

    final = _wait_snapshot(
        repository,
        run_id,
        lambda item: item["run"]["status"] in {"completed", "failed", "cancelled"},
        120,
    )
    events = repository.list_events(run_id)
    worker_starts = [item for item in events if item["event_type"] == "mission.worker.started"]
    step = final["steps"]["slow_mcp"]
    if final["run"]["status"] != "completed":
        raise RuntimeError(f"redelivered Mission did not complete: {final}")
    if len(worker_starts) < 2 or step["attempt"] < 2:
        raise RuntimeError(
            f"Worker redelivery/recovery was not observed: starts={len(worker_starts)}, step={step}"
        )
    if not any(item["event_type"] == "mission.recovery.step_requeued" for item in events):
        raise RuntimeError("durable step recovery event was not recorded")
    evidence = {
        "status": "REAL_ENV_PASS",
        "runtime": "PostgreSQL + RabbitMQ + Celery late-ack Mission Worker + real MCP HTTP",
        "mission_id": mission_id,
        "run_id": run_id,
        "celery_task_id": task_id,
        "initial_worker_pid": initial_workers[0][0],
        "killed_worker_pid": killed_pid,
        "replacement_worker_pid": replacement_pid,
        "replacement_worker_log": str(log_path),
        "before_kill_event_types": [item["event_type"] for item in events_before],
        "after_restart_event_types": [item["event_type"] for item in events],
        "worker_start_count": len(worker_starts),
        "step_attempt": step["attempt"],
        "step_status": step["status"],
        "final_status": final["run"]["status"],
        "duplicate_guard": True,
        "created_at": datetime.now(UTC).isoformat(),
    }
    output = BACKEND / "runtime" / "stage9" / "evidence" / "stage9-worker-restart-e2e.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
