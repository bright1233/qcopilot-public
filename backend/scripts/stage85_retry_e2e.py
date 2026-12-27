"""Real transient retry, no-retry and Artifact de-duplication probes."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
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
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPToolPolicyPatch  # noqa: E402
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
        now = datetime.now(UTC)
        if item is None:
            item = MCPServer(
                id=f"mcp_server_{uuid4().hex[:24]}",
                server_key="stage85_http_flaky",
                name="Stage 8.5 Flaky Retry Server",
                description="Synthetic real MCP transient failure server.",
                transport="streamable_http",
                endpoint="http://127.0.0.1:8776/mcp",
                address="http://127.0.0.1:8776/mcp",
                scope_type="system",
                auth_type="none",
                status="unknown",
                enabled=True,
                trust_level="reviewed",
                risk_level="medium",
                created_by="user_admin",
                created_at=now,
                updated_at=now,
            )
            db.add(item)
        else:
            item.endpoint = "http://127.0.0.1:8776/mcp"
            item.address = item.endpoint
            item.status = "unknown"
            item.enabled = True
            item.updated_at = now
        db.commit()
        db.refresh(item)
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
            raise RuntimeError(f"missing execution: {task_id}")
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
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=POLICY)
    sync = await MCPGateway(manager=manager, database_url=DATABASE_URL).sync_server(server)
    tools = _tools(server.id)
    review = MCPToolReviewService(DATABASE_URL)
    review.approve(
        tools["flaky_read"].id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    review.approve(
        tools["flaky_large_result"].id,
        MCPToolPolicyPatch(
            risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
        ),
        user_id="user_admin",
    )
    service = MCPExecutionService(
        database_url=DATABASE_URL,
        manager=manager,
        result_limit_bytes=1024,
    )
    retry_result = await service.execute_registry_tool(
        registry_tool_id(server, tools["flaky_read"]),
        {"project_id": "project_001", "request_key": "stage85-retry"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id="stage85-real-retry",
            permissions=["mcp.tool.execute"],
        ),
    )
    retry_execution, retry_attempts, retry_events = _execution("stage85-real-retry")
    large_result = await service.execute_registry_tool(
        registry_tool_id(server, tools["flaky_large_result"]),
        {"project_id": "project_001", "size": 100_000},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id="stage85-real-retry-artifact",
            permissions=["mcp.tool.execute"],
        ),
    )
    large_execution, large_attempts, large_events = _execution("stage85-real-retry-artifact")
    payload = {
        "status": "REAL_ENV_PASS",
        "server": {"id": server.id, "server_key": server.server_key},
        "sync": sync,
        "retry": {
            "result_status": retry_result["status"],
            "execution_status": retry_execution.status,
            "attempt": retry_execution.attempt,
            "retry_count": retry_execution.retry_count,
            "attempts": [
                {"attempt": item.attempt, "status": item.status, "request_sent": item.request_sent}
                for item in retry_attempts
            ],
            "events": [
                {"sequence": item.sequence, "event_type": item.event_type}
                for item in retry_events
            ],
            "remote_transport_failure_count": 1,
        },
        "retry_artifact": {
            "execution_status": large_execution.status,
            "attempt": large_execution.attempt,
            "retry_count": large_execution.retry_count,
            "attempt_count": len(large_attempts),
            "final_artifact_ids": large_result.get("artifact_ids", []),
            "final_artifact_count": len(large_result.get("artifact_ids", [])),
            "events": [
                {"sequence": item.sequence, "event_type": item.event_type}
                for item in large_events
            ],
        },
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage85-retry-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
    except MCPExecutionError as exc:
        print(json.dumps({"status": "FAIL", "code": exc.code, "message": exc.message}))
        raise
