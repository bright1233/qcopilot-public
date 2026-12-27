"""Real mcp.local process kill/restart and recovery matrix probe."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import psutil
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models  # noqa: E402,F401
from app.db.models import MCPExecution, MCPExecutionAttempt, MCPServer, MCPTool  # noqa: E402
from app.mcp.execution import MCPExecutionService  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
WORKER_MARKER = "--hostname=stage8-mcp@localhost"


def _server_and_tools() -> tuple[MCPServer, dict[str, MCPTool]]:
    with _session_factory(DATABASE_URL)() as db:
        server = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage85_stdio_catalog")
        )
        if server is None:
            raise RuntimeError("stage85_stdio_catalog is not seeded")
        tools = {
            item.remote_name: item
            for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server.id))
        }
        db.expunge(server)
        for item in tools.values():
            db.expunge(item)
        return server, tools


def _snapshot(task_id: str) -> dict[str, Any] | None:
    with _session_factory(DATABASE_URL)() as db:
        execution = db.scalar(
            select(MCPExecution)
            .where(MCPExecution.task_id == task_id)
            .order_by(MCPExecution.created_at.desc())
        )
        if execution is None:
            return None
        attempts = list(
            db.scalars(
                select(MCPExecutionAttempt)
                .where(MCPExecutionAttempt.execution_id == execution.id)
                .order_by(MCPExecutionAttempt.attempt)
            )
        )
        return {
            "id": execution.id,
            "status": execution.status,
            "attempt": execution.attempt,
            "retry_count": execution.retry_count,
            "cancel_requested": execution.cancel_requested,
            "confirmation_id": execution.confirmation_id,
            "attempts": [
                {
                    "attempt": item.attempt,
                    "status": item.status,
                    "request_sent": item.request_sent,
                }
                for item in attempts
            ],
        }


def _wait_for(task_id: str, predicate, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] | None = None
    while time.time() < deadline:
        last = _snapshot(task_id)
        if last is not None and predicate(last):
            return last
        time.sleep(0.25)
    raise TimeoutError(f"execution did not reach expected state: {task_id}: {last}")


def _worker_process() -> psutil.Process:
    candidates: list[psutil.Process] = []
    for process in psutil.process_iter(["pid", "cmdline"]):
        try:
            command = " ".join(process.info.get("cmdline") or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if WORKER_MARKER in command and "celery" in command.lower():
            candidates.append(process)
    if not candidates:
        raise RuntimeError("stage8-mcp worker process not found")
    return sorted(candidates, key=lambda item: item.pid)[0]


def _kill_worker() -> int:
    process = _worker_process()
    pid = process.pid
    children = process.children(recursive=True)
    process.kill()
    for child in children:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    gone, _ = psutil.wait_procs([process, *children], timeout=10)
    if process.is_running() and process not in gone:
        raise RuntimeError(f"worker process did not exit: {pid}")
    return pid


def _start_worker() -> int:
    environment = os.environ.copy()
    log_dir = ROOT / "runtime" / "stage85" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    output = (log_dir / "mcp-worker-recovery-out.log").open("ab")
    error = (log_dir / "mcp-worker-recovery-err.log").open("ab")
    process = subprocess.Popen(
        [
            str(Path(sys.executable).parent / "Scripts" / "celery.exe"),
            "-A",
            "app.workflow.celery_app",
            "worker",
            "--loglevel=WARNING",
            "--hostname=stage8-mcp@localhost",
            "--queues=mcp.local",
            "--concurrency=1",
            "--pool=solo",
        ],
        cwd=BACKEND,
        env=environment,
        stdout=output,
        stderr=error,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        close_fds=True,
    )
    return process.pid


def _restart_worker() -> dict[str, int]:
    killed = _kill_worker()
    restarted = _start_worker()
    time.sleep(4)
    return {"killed_pid": killed, "restarted_pid": restarted}


def _prepare(
    service: MCPExecutionService,
    server: MCPServer,
    tool: MCPTool,
    *,
    task_id: str,
    params: dict[str, Any],
    confirmed: bool,
) -> dict[str, Any]:
    import asyncio

    return asyncio.run(
        service.execute_registry_tool(
            registry_tool_id(server, tool),
            params,
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id=task_id,
                permissions=["mcp.tool.execute"],
                metadata={"mcp_prepare_only": True, "confirmed": confirmed},
            ),
        )
    )


def _send(
    server: MCPServer,
    tool: MCPTool,
    task_id: str,
    params: dict[str, Any],
    *,
    confirmed: bool,
    confirmation_id: str | None = None,
) -> str:
    return celery_app.send_task(
        "qcopilot.mcp.local.execute",
        args=[
            registry_tool_id(server, tool),
            params,
            {
                "user_id": "user_admin",
                "project_id": "project_001",
                "task_id": task_id,
                "permissions": ["mcp.tool.execute"],
                "metadata": {
                    "confirmed": confirmed,
                    **({"confirmation_id": confirmation_id} if confirmation_id else {}),
                },
            },
        ],
        queue="mcp.local",
    ).id


def main() -> dict[str, Any]:
    server, tools = _server_and_tools()
    service = MCPExecutionService(database_url=DATABASE_URL)
    slow_read = tools["slow_read"]
    slow_write = tools["slow_write"]
    tag = uuid4().hex[:8]

    busy_task = f"stage85-queued-busy-{tag}"
    _prepare(
        service,
        server,
        slow_read,
        task_id=busy_task,
        params={"project_id": "project_001", "delay_seconds": 10},
        confirmed=True,
    )
    _send(
        server,
        slow_read,
        busy_task,
        {"project_id": "project_001", "delay_seconds": 10},
        confirmed=True,
    )
    _wait_for(
        busy_task,
        lambda value: value["status"] == "running"
        and value["attempts"][-1]["request_sent"],
    )
    running_read_before = _snapshot(busy_task)

    queued_task = f"stage85-queued-second-{tag}"
    _prepare(
        service,
        server,
        slow_read,
        task_id=queued_task,
        params={"project_id": "project_001", "delay_seconds": 1},
        confirmed=True,
    )
    _send(
        server,
        slow_read,
        queued_task,
        {"project_id": "project_001", "delay_seconds": 1},
        confirmed=True,
    )
    queued_before_restart = _wait_for(
        queued_task, lambda value: value["status"] in {"pending", "running"}
    )
    recovery_busy = _restart_worker()
    busy_after = _wait_for(busy_task, lambda value: value["status"] == "completed")
    queued_after = _wait_for(queued_task, lambda value: value["status"] == "completed")

    waiting_task = f"stage85-waiting-user-{tag}"
    waiting = _prepare(
        service,
        server,
        slow_write,
        task_id=waiting_task,
        params={"record_id": "stage85-waiting", "project_id": "project_001", "value": "frozen"},
        confirmed=False,
    )
    waiting_restart = _restart_worker()
    waiting_before_confirm = _wait_for(
        waiting_task, lambda value: value["status"] == "waiting_user"
    )
    _send(
        server,
        slow_write,
        f"stage85-waiting-confirm-task-{tag}",
        {"record_id": "ignored", "project_id": "project_001", "value": "not-used"},
        confirmed=True,
        confirmation_id=waiting["execution_id"],
    )
    with _session_factory(DATABASE_URL)() as db:
        execution = db.get(MCPExecution, waiting["execution_id"])
        if execution is None:
            raise RuntimeError("waiting confirmation snapshot disappeared")
        confirmation_payload = {"id": execution.id, "params": execution.request_summary_json}
    waiting_after = _wait_for(waiting_task, lambda value: value["status"] == "completed")

    write_task = f"stage85-running-write-recovery-{tag}"
    _prepare(
        service,
        server,
        slow_write,
        task_id=write_task,
        params={"record_id": "stage85-running-write", "project_id": "project_001", "value": "once"},
        confirmed=True,
    )
    _send(
        server,
        slow_write,
        write_task,
        {"record_id": "stage85-running-write", "project_id": "project_001", "value": "once"},
        confirmed=True,
    )
    _wait_for(
        write_task,
        lambda value: value["status"] == "running"
        and value["attempts"][-1]["request_sent"],
    )
    write_restart = _restart_worker()
    write_after = _wait_for(write_task, lambda value: value["status"] == "unknown_outcome")

    payload = {
        "status": "REAL_ENV_PASS",
        "worker_runtime": "mcp.local / Celery / solo",
        "queued": {
            "before_restart": queued_before_restart,
            "after_restart": queued_after,
            "recovery_process": recovery_busy,
            "remote_execution_attempts": len(queued_after["attempts"]),
        },
        "waiting_user": {
            "prepare": waiting,
            "after_restart_before_confirm": waiting_before_confirm,
            "after_confirm": waiting_after,
            "confirmation_snapshot": confirmation_payload,
            "recovery_process": waiting_restart,
        },
        "running_read_only": {
            "before_restart": running_read_before,
            "after_restart": busy_after,
        },
        "running_write": {"after_restart": write_after, "recovery_process": write_restart},
        "worker_restart_count": 3,
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    for name in ("stage85-mcp-local-restart.json", "stage85-recovery-matrix.json"):
        (evidence / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    main()
