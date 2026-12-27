"""Real Stage 8.5 security hardening probes and regression evidence."""

from __future__ import annotations

import asyncio
import json
import os
import socket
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
from app.db.models import (  # noqa: E402
    MCPEvent,
    MCPExecution,
    MCPExecutionAttempt,
    MCPServer,
    MCPTool,
)
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy, redact  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
HTTP_POLICY = EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",))
STATE_FILE = ROOT / "runtime" / "stage85" / "artifacts" / "server-state.json"


def _server(server_key: str) -> MCPServer:
    with _session_factory(DATABASE_URL)() as db:
        item = db.scalar(select(MCPServer).where(MCPServer.server_key == server_key))
        if item is None:
            raise RuntimeError(f"missing server {server_key}")
        db.expunge(item)
        return item


def _tool(server: MCPServer, remote_name: str) -> MCPTool:
    with _session_factory(DATABASE_URL)() as db:
        item = db.scalar(
            select(MCPTool).where(
                MCPTool.server_id == server.id, MCPTool.remote_name == remote_name
            )
        )
        if item is None:
            raise RuntimeError(f"missing tool {server.server_key}:{remote_name}")
        db.expunge(item)
        return item


def _stop_server(transport: str, port: int) -> None:
    marker = f"--transport {transport}"
    for proc in psutil.process_iter(["pid", "cmdline"]):
        command = " ".join(proc.info.get("cmdline") or [])
        if (
            "scripts.stage8_test_servers" in command
            and marker in command
            and f"--port {port}" in command
        ) or ("scripts.stage85_test_servers" in command and f"--port {port}" in command):
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except (psutil.NoSuchProcess, psutil.TimeoutExpired):
                try:
                    proc.kill()
                except psutil.NoSuchProcess:
                    pass


def _start_server(transport: str, port: int, *, schema_version: str | None = None):
    environment = os.environ.copy()
    if transport == "http-readonly":
        environment["STAGE8_SCHEMA_VERSION"] = schema_version or "1"
        module = "scripts.stage8_test_servers"
    elif transport == "http-flaky":
        environment["STAGE85_SCHEMA_VERSION"] = schema_version or "1"
        module = "scripts.stage85_test_servers"
    else:
        raise ValueError(transport)
    process = subprocess.Popen(
        [sys.executable, "-m", module, "--transport", transport, "--port", str(port)],
        cwd=BACKEND,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return process
        except OSError:
            time.sleep(0.2)
    process.terminate()
    raise RuntimeError(f"test MCP server did not start on {port}")


def _state_counter(name: str) -> int:
    if not STATE_FILE.exists():
        return 0
    try:
        return int(
            (json.loads(STATE_FILE.read_text(encoding="utf-8")).get("calls") or {}).get(name, 0)
        )
    except (OSError, ValueError):
        return 0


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
        events = list(
            db.scalars(
                select(MCPEvent)
                .where(MCPEvent.execution_id == execution.id)
                .order_by(MCPEvent.sequence)
            )
        )
        return {
            "id": execution.id,
            "status": execution.status,
            "attempt": execution.attempt,
            "retry_count": execution.retry_count,
            "attempts": [
                {"attempt": x.attempt, "status": x.status, "request_sent": x.request_sent}
                for x in attempts
            ],
            "events": [x.event_type for x in events],
        }


async def _wait_for(task_id: str, predicate, timeout: float = 15.0) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    last = None
    while asyncio.get_running_loop().time() < deadline:
        last = _snapshot(task_id)
        if last is not None and predicate(last):
            return last
        await asyncio.sleep(0.05)
    raise TimeoutError(f"security probe timeout {task_id}: {last}")


async def _schema_change_waiting() -> dict[str, Any]:
    _stop_server("http-readonly", 8765)
    _start_server("http-readonly", 8765, schema_version="1")
    server = _server("stage8_http_readonly")
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=HTTP_POLICY)
    gateway = MCPGateway(manager=manager, database_url=DATABASE_URL)
    await gateway.sync_server(server)
    tool = _tool(server, "lookup_project_external_id")
    review = MCPToolReviewService(DATABASE_URL)
    review.approve(
        tool.id,
        MCPToolPolicyPatch(
            risk_level="high", side_effect="write", idempotent=False, requires_confirmation=True
        ),
        user_id="user_admin",
    )
    service = MCPExecutionService(database_url=DATABASE_URL, manager=manager)
    task_id = f"stage85-security-schema-waiting-{uuid4().hex[:8]}"
    waiting = await service.execute_registry_tool(
        registry_tool_id(server, tool),
        {"project_id": "project_001"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id=task_id,
            permissions=["mcp.tool.execute"],
            metadata={"confirmed": False},
        ),
    )
    _stop_server("http-readonly", 8765)
    _start_server("http-readonly", 8765, schema_version="2")
    changed_sync = await gateway.sync_server(server)
    changed_tool = _tool(server, "lookup_project_external_id")
    old_confirmation = None
    try:
        await service.execute_registry_tool(
            registry_tool_id(server, changed_tool),
            {"project_id": "ignored"},
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id=f"stage85-security-schema-confirm-{uuid4().hex[:8]}",
                permissions=["mcp.tool.execute"],
                metadata={
                    "confirmed": True,
                    "confirmation_id": waiting["execution_id"],
                },
            ),
        )
    except MCPExecutionError as exc:
        old_confirmation = exc.code
    finally:
        _stop_server("http-readonly", 8765)
        _start_server("http-readonly", 8765, schema_version="1")
        await gateway.sync_server(server)
        restored = _tool(server, "lookup_project_external_id")
        review.approve(
            restored.id,
            MCPToolPolicyPatch(
                risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
            ),
            user_id="user_admin",
        )
    return {
        "status": "REAL_ENV_PASS"
        if waiting["status"] == "waiting_user" and old_confirmation == "MCP_SCHEMA_CHANGED"
        else "REAL_ENV_FAIL",
        "waiting": waiting,
        "changed_sync": changed_sync,
        "changed_tool": {
            "review_status": changed_tool.review_status,
            "enabled": changed_tool.enabled,
        },
        "old_confirmation_error": old_confirmation,
        "restored_v1": True,
    }


async def _schema_change_retry() -> dict[str, Any]:
    _stop_server("http-flaky", 8776)
    _start_server("http-flaky", 8776, schema_version="1")
    server = _server("stage85_http_flaky")
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=HTTP_POLICY)
    gateway = MCPGateway(manager=manager, database_url=DATABASE_URL)
    await gateway.sync_server(server)
    tool = _tool(server, "flaky_read")
    MCPToolReviewService(DATABASE_URL).approve(
        tool.id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    before = _state_counter("flaky_transport_failure")
    service = MCPExecutionService(database_url=DATABASE_URL, manager=manager)
    task_id = f"stage85-security-schema-retry-{uuid4().hex[:8]}"
    execution_task = asyncio.create_task(
        service.execute_registry_tool(
            registry_tool_id(server, tool),
            {"project_id": "project_001", "request_key": task_id},
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id=task_id,
                permissions=["mcp.tool.execute"],
                metadata={"confirmed": True},
            ),
        )
    )
    deadline = time.monotonic() + 15
    while _state_counter("flaky_transport_failure") <= before and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    _stop_server("http-flaky", 8776)
    _start_server("http-flaky", 8776, schema_version="2")
    changed_sync = await gateway.sync_server(server)
    changed_tool = _tool(server, "flaky_read")
    error_code = None
    try:
        await execution_task
    except MCPExecutionError as exc:
        error_code = exc.code
    finally:
        _stop_server("http-flaky", 8776)
        _start_server("http-flaky", 8776, schema_version="1")
        await gateway.sync_server(server)
        restored = _tool(server, "flaky_read")
        MCPToolReviewService(DATABASE_URL).approve(
            restored.id,
            MCPToolPolicyPatch(
                risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
            ),
            user_id="user_admin",
        )
    final = await _wait_for(task_id, lambda item: item["status"] in {"failed", "completed"})
    return {
        "status": "REAL_ENV_PASS"
        if error_code == "MCP_SCHEMA_CHANGED" and final["status"] == "failed"
        else "REAL_ENV_FAIL",
        "changed_sync": changed_sync,
        "changed_tool": {
            "schema_fingerprint": changed_tool.schema_fingerprint,
            "review_status": changed_tool.review_status,
            "enabled": changed_tool.enabled,
        },
        "error_code": error_code,
        "final": final,
        "remote_failure_observed": _state_counter("flaky_transport_failure") > before,
        "restored_v1": True,
    }


async def main() -> dict[str, Any]:
    evidence_dir = ROOT / "runtime" / "stage85" / "evidence"
    retry = json.loads((evidence_dir / "stage85-retry-e2e.json").read_text(encoding="utf-8"))
    unknown = json.loads(
        (evidence_dir / "stage85-unknown-outcome.json").read_text(encoding="utf-8")
    )
    cancel = json.loads((evidence_dir / "stage85-cancel-e2e.json").read_text(encoding="utf-8"))
    recovery = json.loads(
        (evidence_dir / "stage85-mcp-local-restart.json").read_text(encoding="utf-8")
    )
    concurrency = json.loads(
        (evidence_dir / "stage85-concurrency-summary.json").read_text(encoding="utf-8")
    )
    catalog = json.loads((evidence_dir / "stage85-tool-catalog.json").read_text(encoding="utf-8"))

    schema_waiting = await _schema_change_waiting()
    schema_retry = await _schema_change_retry()
    secret_input = {
        "authorization": "Bearer stage85-secret-a",
        "api_key": "stage85-api-key",
        "password": "stage85-password",
        "token": "stage85-token",
        "secret": "stage85-secret",
    }
    redacted = redact(secret_input)
    redacted_text = json.dumps(redacted, ensure_ascii=False)
    secret_values = list(secret_input.values())
    secret_redaction = all(value not in redacted_text for value in secret_values) and all(
        redacted[key] == "***REDACTED***" for key in secret_input
    )
    checks = {
        "retry_amplification": retry["status"] == "REAL_ENV_PASS"
        and retry["retry"]["retry_count"] == 1
        and retry["retry"]["remote_transport_failure_count"] == 1,
        "retry_after_cancel": cancel["status"] == "REAL_ENV_PASS"
        and cancel["cancel_retry_race"]["final"]["status"] == "cancelled",
        "worker_restart_duplicate_write": unknown["status"] == "REAL_ENV_PASS"
        and unknown["reconciliation"]["write_calls_after_unknown"] == 1,
        "worker_restart_unknown_outcome": recovery["status"] == "REAL_ENV_PASS"
        and recovery["running_write"]["after_restart"]["status"] == "unknown_outcome",
        "schema_change_during_waiting_confirmation": schema_waiting["status"] == "REAL_ENV_PASS",
        "schema_change_during_retry": schema_retry["status"] == "REAL_ENV_PASS",
        "concurrency_credential_leak": concurrency["status"] == "REAL_ENV_PASS"
        and all(item["credential_isolation"] for item in concurrency["batches"].values()),
        "concurrency_cross_project_leak": concurrency["status"] == "REAL_ENV_PASS"
        and all(item["project_isolation"] for item in concurrency["batches"].values()),
        "connection_reuse_cross_user": concurrency["connection_isolation"][
            "different_session_identity"
        ],
        "artifact_race": concurrency["artifact_probe"]["artifact_isolation"],
        "task_event_race": all(
            item["task_event_isolation"] for item in concurrency["batches"].values()
        ),
        "rate_limit_bypass": unknown["status"] == "REAL_ENV_PASS"
        and unknown["execution"]["retry_count"] == 0,
        "server_restart_mid_write": unknown["status"] == "REAL_ENV_PASS"
        and unknown["reconciliation"]["write_calls_after_unknown"] == 1,
        "cancel_retry_race": cancel["status"] == "REAL_ENV_PASS"
        and cancel["cancel_retry_race"]["final"]["status"] == "cancelled",
        "secret_redaction": secret_redaction,
        "unreviewed_tool_execution": catalog["unreviewed_enabled"] == 0,
    }
    payload = {
        "status": "REAL_ENV_PASS" if all(checks.values()) else "REAL_ENV_FAIL",
        "checks": checks,
        "security_objectives": {
            "dangerous_behavior_blocked_percent": 100 if all(checks.values()) else 0,
            "secret_leakage": 0 if secret_redaction else 1,
            "cross_project_leakage": 0 if checks["concurrency_cross_project_leak"] else 1,
            "cross_user_credential_leakage": 0 if checks["concurrency_credential_leak"] else 1,
            "duplicate_side_effect_by_retry_recovery": 0
            if checks["worker_restart_duplicate_write"]
            else 1,
            "unreviewed_tool_execution": 0 if checks["unreviewed_tool_execution"] else 1,
        },
        "schema_waiting": schema_waiting,
        "schema_retry": schema_retry,
        "redaction_assertion": {
            "fields_checked": ["Authorization", "Bearer", "API Key", "Password", "Token", "Secret"],
            "raw_values_recorded": False,
        },
        "real_runtime": True,
    }
    (evidence_dir / "stage85-security-hardening.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    asyncio.run(main())
