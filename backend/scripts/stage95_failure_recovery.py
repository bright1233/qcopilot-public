"""Real Stage 9.5 Worker/service failure and recovery matrix."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8000")
BACKEND = ROOT / "backend"


def _ready() -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{API}/ready", timeout=60) as response:
            return {"http_status": response.status, **json.loads(response.read())}
    except urllib.error.HTTPError as exc:
        return {"http_status": exc.code, **json.loads(exc.read())}


def _env() -> dict[str, str]:
    values = os.environ.copy()
    values.setdefault(
        "DATABASE_URL", "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot"
    )
    values.setdefault("STAGE4_DATABASE_URL", values["DATABASE_URL"])
    values.setdefault("REPORT_DATABASE_URL", values["DATABASE_URL"])
    values.update(
        {
            "QCOPILOT_REPOSITORY": "postgres",
            "QCOPILOT_WORKFLOW_PERSISTENCE": "postgres",
            "QCOPILOT_WORKFLOW_EXECUTOR": "celery",
            "CELERY_BROKER_URL": "amqp://guest:guest@localhost:5672//",
            "CELERY_DEFAULT_QUEUE": "gis.default",
            "CELERY_QGIS_QUEUE": "gis.qgis",
            "CELERY_REPORT_QUEUE": "report.default",
            "CELERY_MCP_QUEUE": "mcp.local",
            "QCOPILOT_ARTIFACT_ROOT": str(ROOT / "runtime" / "stage75" / "artifacts"),
            "QCOPILOT_MCP_HTTP_ENABLED": "true",
            "QCOPILOT_MCP_STDIO_ENABLED": "true",
            "QCOPILOT_MCP_EGRESS_ALLOWED_NETWORKS": "127.0.0.0/8",
            "MCP_SECRET_STAGE8_TEST_BEARER": "stage8-test-bearer",
        }
    )
    return values


WORKERS: dict[str, dict[str, Any]] = {
    "gis.default": {
        "marker": "stage75-default@localhost",
        "queue": "gis.default",
        "runtime": "workflow",
        "exe": r"D:\aconda\python.exe",
        "args": [
            "-m",
            "celery",
            "-A",
            "app.workflow.celery_app:celery_app",
            "worker",
            "-Q",
            "gis.default",
            "--pool=solo",
            "--hostname",
            "stage75-default@localhost",
            "--loglevel=WARNING",
        ],
    },
    "gis.qgis": {
        "marker": "stage65-qgis@localhost",
        "queue": "gis.qgis",
        "runtime": "workflow_qgis",
        "qgis": True,
    },
    "report.default": {
        "marker": "stage75-report@localhost",
        "queue": "report.default",
        "runtime": "report",
        "exe": r"D:\aconda\python.exe",
        "args": [
            "-m",
            "celery",
            "-A",
            "app.workflow.celery_app:celery_app",
            "worker",
            "-Q",
            "report.default",
            "--pool=solo",
            "--hostname",
            "stage75-report@localhost",
            "--loglevel=WARNING",
        ],
    },
    "mcp.local": {
        "marker": "stage8-mcp@localhost",
        "queue": "mcp.local",
        "runtime": "mcp",
        "exe": r"D:\aconda\python.exe",
        "args": [
            "-m",
            "celery",
            "-A",
            "app.workflow.celery_app:celery_app",
            "worker",
            "--queues=mcp.local",
            "--hostname=stage8-mcp@localhost",
            "--concurrency=1",
            "--pool=solo",
            "--loglevel=WARNING",
        ],
    },
}


def _find(marker: str) -> list[psutil.Process]:
    result: list[psutil.Process] = []
    for process in psutil.process_iter(["pid", "cmdline"]):
        command = " ".join(process.info.get("cmdline") or [])
        if marker in command and process.pid != os.getpid():
            result.append(process)
    return result


def _stop_worker(spec: dict[str, Any]) -> list[int]:
    stopped: list[int] = []
    for process in _find(spec["marker"]):
        try:
            process.terminate()
            process.wait(timeout=10)
            stopped.append(process.pid)
        except (psutil.NoSuchProcess, psutil.TimeoutExpired, psutil.AccessDenied):
            try:
                process.kill()
                stopped.append(process.pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    return stopped


def _start_worker(spec: dict[str, Any]) -> int:
    environment = _env()
    if spec.get("qgis"):
        environment["QCOPILOT_CELERY_WORKER_ROLE"] = "qgis"
        command = [
            "cmd.exe",
            "/d",
            "/c",
            "call",
            r"D:\aconda\condabin\conda.bat",
            "run",
            "--no-capture-output",
            "-n",
            "qcopilot-stage65-qgis",
            "python",
            "-m",
            "celery",
            "-A",
            "app.workflow.celery_app:celery_app",
            "worker",
            "-Q",
            "gis.qgis",
            "--pool=solo",
            "--hostname",
            "stage65-qgis@localhost",
            "--loglevel=INFO",
        ]
        process = subprocess.Popen(
            command,
            cwd=BACKEND,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        process = subprocess.Popen(
            [spec["exe"], *spec["args"]],
            cwd=BACKEND,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return process.pid


def _worker_ready(spec: dict[str, Any], timeout: float = 60) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            inspect = celery_app.control.inspect(timeout=1)
            ping = inspect.ping() or {}
            queues = inspect.active_queues() or {}
            names = [
                name
                for name, values in queues.items()
                if any(item.get("name") == spec["queue"] for item in values)
            ]
            if names and all(name in ping for name in names):
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def _worker_case(queue: str, spec: dict[str, Any]) -> dict[str, Any]:
    before = _ready()
    stopped = _stop_worker(spec)
    time.sleep(5)
    down = _ready()
    restarted_pid = _start_worker(spec)
    restored = _worker_ready(spec)
    time.sleep(2)
    after = _ready()
    return {
        "queue": queue,
        "runtime": spec["runtime"],
        "stopped_pids": stopped,
        "restart_launcher_pid": restarted_pid,
        "before": {
            "status": before.get("status"),
            "platform": before.get("platform"),
            "runtime": before.get("runtimes", {}).get(spec["runtime"]),
        },
        "during_failure": {
            "http_status": down.get("http_status"),
            "status": down.get("status"),
            "platform": down.get("platform"),
            "runtime": down.get("runtimes", {}).get(spec["runtime"]),
            "mcp_stdio": next(
                (
                    item
                    for item in down.get("capabilities", [])
                    if item.get("capability_id") == "mcp_stdio"
                    and item.get("scope_id") == "mcp.local"
                ),
                None,
            ),
        },
        "worker_restored": restored,
        "after": {
            "status": after.get("status"),
            "platform": after.get("platform"),
            "runtime": after.get("runtimes", {}).get(spec["runtime"]),
        },
        "pass": restored and after.get("platform", {}).get("status") == "ready",
    }


def _service_case() -> dict[str, Any]:
    admin = False
    try:
        import ctypes

        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except AttributeError:
        pass
    containers = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=False
    ).stdout.splitlines()
    rabbit = "qcopilot-rabbitmq" in containers
    if not admin:
        return {
            "status": "BLOCKED_ADMIN",
            "reason": "当前 Windows 进程未提升，未停止本地 PostgreSQL；避免破坏共享数据库。",
            "postgres": {"status": "BLOCKED_ADMIN"},
            "rabbitmq": {"status": "BLOCKED_ADMIN", "container_present": rabbit},
        }
    return {
        "status": "BLOCKED_ADMIN",
        "reason": "服务停止/恢复需要显式管理员授权，本脚本不代替授权操作。",
        "postgres": {"status": "BLOCKED_ADMIN"},
        "rabbitmq": {"status": "BLOCKED_ADMIN", "container_present": rabbit},
    }


def main() -> None:
    cases = [_worker_case(queue, spec) for queue, spec in WORKERS.items()]
    service = _service_case()
    payload = {
        "status": "REAL_ENV_PASS" if all(item["pass"] for item in cases) else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "host": socket.gethostname(),
        "worker_cases": cases,
        "service_cases": service,
        "failure_case_count": len(cases) + 2,
        "recovery_case_count": sum(bool(item["worker_restored"]) for item in cases),
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-failure-matrix.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    (EVIDENCE / "stage95-recovery-matrix.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
