"""Real cancellation probes across waiting, queued, running and retry states."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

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
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPToolPolicyPatch  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


def _server_tools(server_key: str) -> tuple[MCPServer, dict[str, MCPTool]]:
    with _session_factory(DATABASE_URL)() as db:
        server = db.scalar(select(MCPServer).where(MCPServer.server_key == server_key))
        if server is None:
            raise RuntimeError(f"missing server: {server_key}")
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
            "cancel_requested": execution.cancel_requested,
            "attempts": [
                {"attempt": item.attempt, "status": item.status, "request_sent": item.request_sent}
                for item in attempts
            ],
            "events": [
                {"sequence": item.sequence, "event_type": item.event_type} for item in events
            ],
        }


async def _wait_for(task_id: str, predicate, timeout: float = 30.0) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    last = None
    while asyncio.get_running_loop().time() < deadline:
        last = _snapshot(task_id)
        if last is not None and predicate(last):
            return last
        await asyncio.sleep(0.05)
    raise TimeoutError(f"execution did not reach expected state: {task_id}: {last}")


def _context(task_id: str, metadata: dict[str, Any] | None = None) -> ToolContext:
    return ToolContext(
        user_id="user_admin",
        project_id="project_001",
        task_id=task_id,
        permissions=["mcp.tool.execute"],
        metadata=metadata or {},
    )


async def _prepare(
    service: MCPExecutionService,
    server: MCPServer,
    tool: MCPTool,
    task_id: str,
    params: dict[str, Any],
    *,
    confirmed: bool,
) -> dict[str, Any]:
    return await service.execute_registry_tool(
        registry_tool_id(server, tool),
        params,
        _context(task_id, {"mcp_prepare_only": True, "confirmed": confirmed}),
    )


def _send_stdio(server: MCPServer, tool: MCPTool, task_id: str, params: dict[str, Any]) -> str:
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
                "metadata": {"confirmed": True},
            },
        ],
        queue="mcp.local",
    ).id


async def _running_cancel(
    service: MCPExecutionService,
    server: MCPServer,
    tool: MCPTool,
    task_id: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    execution_task = asyncio.create_task(
        service.execute_registry_tool(
            registry_tool_id(server, tool), params, _context(task_id, {"confirmed": True})
        )
    )
    running = await _wait_for(
        task_id,
        lambda value: value["status"] == "running"
        and value["attempts"]
        and value["attempts"][-1]["request_sent"],
    )
    cancel_result = service.cancel(running["id"], actor_id="user_admin")
    try:
        await execution_task
    except BaseException:
        pass
    final = await _wait_for(task_id, lambda value: value["status"] == "cancelled")
    return {"cancel": cancel_result, "running": running, "final": final}


async def main() -> dict[str, Any]:
    stdio_server, stdio_tools = _server_tools("stage85_stdio_catalog")
    http_server, http_tools = _server_tools("stage85_http_flaky")
    review = MCPToolReviewService(DATABASE_URL)
    review.approve(
        http_tools["slow_read"].id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    review.approve(
        http_tools["slow_write"].id,
        MCPToolPolicyPatch(
            risk_level="high", side_effect="write", idempotent=False, requires_confirmation=True
        ),
        user_id="user_admin",
    )
    review.approve(
        http_tools["flaky_read"].id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    service = MCPExecutionService(database_url=DATABASE_URL)
    tag = uuid4().hex[:8]

    waiting_task = f"stage85-cancel-waiting-{tag}"
    waiting = await _prepare(
        service,
        stdio_server,
        stdio_tools["slow_write"],
        waiting_task,
        {"record_id": f"cancel-waiting-{tag}", "project_id": "project_001", "value": "no-call"},
        confirmed=False,
    )
    waiting_cancel = service.cancel(waiting["execution_id"], actor_id="user_admin")
    old_confirmation_error = None
    try:
        await service.execute_registry_tool(
            registry_tool_id(stdio_server, stdio_tools["slow_write"]),
            {"record_id": "ignored", "project_id": "project_001", "value": "ignored"},
            _context(
                f"stage85-cancel-old-confirm-{tag}",
                {"confirmed": True, "confirmation_id": waiting["execution_id"]},
            ),
        )
    except MCPExecutionError as exc:
        old_confirmation_error = exc.code
    waiting_final = _snapshot(waiting_task)

    busy_task = f"stage85-cancel-queued-busy-{tag}"
    await _prepare(
        service,
        stdio_server,
        stdio_tools["slow_read"],
        busy_task,
        {"project_id": "project_001", "delay_seconds": 4},
        confirmed=True,
    )
    _send_stdio(
        stdio_server,
        stdio_tools["slow_read"],
        busy_task,
        {"project_id": "project_001", "delay_seconds": 4},
    )
    await _wait_for(
        busy_task,
        lambda value: value["status"] == "running"
        and value["attempts"][-1]["request_sent"],
    )
    queued_task = f"stage85-cancel-queued-{tag}"
    queued = await _prepare(
        service,
        stdio_server,
        stdio_tools["slow_read"],
        queued_task,
        {"project_id": "project_001", "delay_seconds": 1},
        confirmed=True,
    )
    _send_stdio(
        stdio_server,
        stdio_tools["slow_read"],
        queued_task,
        {"project_id": "project_001", "delay_seconds": 1},
    )
    queued_cancel = service.cancel(queued["execution_id"], actor_id="user_admin")
    await _wait_for(busy_task, lambda value: value["status"] in {"completed", "cancelled"})
    queued_final = await _wait_for(queued_task, lambda value: value["status"] == "cancelled")

    running_read = await _running_cancel(
        service,
        http_server,
        http_tools["slow_read"],
        f"stage85-cancel-running-read-{tag}",
        {"project_id": "project_001", "delay_seconds": 10},
    )
    running_write = await _running_cancel(
        service,
        http_server,
        http_tools["slow_write"],
        f"stage85-cancel-running-write-{tag}",
        {"record_id": f"cancel-write-{tag}", "project_id": "project_001", "delay_seconds": 10},
    )

    race_task = f"stage85-cancel-retry-race-{tag}"
    race_coro = asyncio.create_task(
        service.execute_registry_tool(
            registry_tool_id(http_server, http_tools["flaky_read"]),
            {"project_id": "project_001", "request_key": f"race-{tag}"},
            _context(race_task, {"confirmed": True}),
        )
    )
    retrying = await _wait_for(
        race_task,
        lambda value: any(item["event_type"] == "mcp.tool.retrying" for item in value["events"]),
    )
    race_cancel = service.cancel(retrying["id"], actor_id="user_admin")
    try:
        await race_coro
    except BaseException:
        pass
    race_final = await _wait_for(race_task, lambda value: value["status"] == "cancelled")

    payload = {
        "status": "REAL_ENV_PASS",
        "waiting_user": {
            "prepare": waiting,
            "cancel": waiting_cancel,
            "final": waiting_final,
            "old_confirmation_error": old_confirmation_error,
            "remote_attempt_count": len((waiting_final or {}).get("attempts", [])),
        },
        "queued_stdio": {"cancel": queued_cancel, "final": queued_final},
        "running_read_http": running_read,
        "running_write_http": running_write,
        "cancel_retry_race": {"retrying": retrying, "cancel": race_cancel, "final": race_final},
        "semantic_rule": "Cancel Request != Remote Side Effect Reverted",
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage85-cancel-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    asyncio.run(main())
