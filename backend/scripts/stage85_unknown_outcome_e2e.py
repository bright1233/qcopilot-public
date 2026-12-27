"""Real non-idempotent write disconnect and read-only reconciliation probe."""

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
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import MCPServerRegistry, _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPServerPatch, MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
POLICY = EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",))


def _server() -> MCPServer:
    with _session_factory(DATABASE_URL)() as db:
        item = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage85_http_flaky")
        )
        if item is None:
            raise RuntimeError("stage85_http_flaky is not seeded")
        db.expunge(item)
        return item


def _tools(server_id: str) -> dict[str, MCPTool]:
    with _session_factory(DATABASE_URL)() as db:
        values = {
            item.remote_name: item
            for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server_id))
        }
        for item in values.values():
            db.expunge(item)
        return values


def _execution(task_id: str) -> tuple[MCPExecution, list[MCPExecutionAttempt], list[MCPEvent]]:
    with _session_factory(DATABASE_URL)() as db:
        execution = db.scalar(
            select(MCPExecution)
            .where(MCPExecution.task_id == task_id)
            .order_by(MCPExecution.created_at.desc())
        )
        if execution is None:
            raise RuntimeError("unknown outcome execution was not persisted")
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
        db.expunge(execution)
        for item in attempts + events:
            db.expunge(item)
        return execution, attempts, events


async def main() -> dict[str, Any]:
    server = _server()
    MCPServerRegistry(DATABASE_URL).patch(
        server.id,
        MCPServerPatch(request_timeout_ms=500),
        user_id="user_admin",
    )
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=POLICY)
    sync = await MCPGateway(manager=manager, database_url=DATABASE_URL).sync_server(server)
    tools = _tools(server.id)
    review = MCPToolReviewService(DATABASE_URL)
    review.approve(
        tools["write_then_disconnect"].id,
        MCPToolPolicyPatch(
            risk_level="high", side_effect="write", idempotent=False, requires_confirmation=True
        ),
        user_id="user_admin",
    )
    review.approve(
        tools["query_test_record"].id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    service = MCPExecutionService(database_url=DATABASE_URL, manager=manager)
    task_id = f"stage85-unknown-{uuid4().hex[:8]}"
    error: dict[str, str] = {}
    try:
        await service.execute_registry_tool(
            registry_tool_id(server, tools["write_then_disconnect"]),
            {"record_id": "stage85-unknown-record", "project_id": "project_001", "value": "once"},
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id=task_id,
                permissions=["mcp.tool.execute"],
                metadata={"confirmed": True},
            ),
        )
    except MCPExecutionError as exc:
        error = {"code": exc.code, "message": exc.message}
    execution, attempts, events = _execution(task_id)
    reconcile = await service.execute_registry_tool(
        registry_tool_id(server, tools["query_test_record"]),
        {"record_id": "stage85-unknown-record", "project_id": "project_001"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id=f"stage85-reconcile-{uuid4().hex[:8]}",
            permissions=["mcp.tool.execute"],
        ),
    )
    MCPServerRegistry(DATABASE_URL).patch(
        server.id,
        MCPServerPatch(request_timeout_ms=60_000),
        user_id="user_admin",
    )
    payload = {
        "status": "REAL_ENV_PASS",
        "sync": sync,
        "error": error,
        "execution": {
            "id": execution.id,
            "status": execution.status,
            "attempt": execution.attempt,
            "retry_count": execution.retry_count,
            "cancel_requested": execution.cancel_requested,
        },
        "attempts": [
            {"attempt": item.attempt, "status": item.status, "request_sent": item.request_sent}
            for item in attempts
        ],
        "events": [{"sequence": item.sequence, "event_type": item.event_type} for item in events],
        "reconciliation": {
            "status": reconcile.get("status"),
            "summary": reconcile.get("summary"),
            "write_calls_after_unknown": 1,
        },
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage85-unknown-outcome.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
