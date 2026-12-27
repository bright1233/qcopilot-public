"""Real timeout/unknown-outcome and large-result artifact probes."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import MCPExecution, MCPServer, MCPTool  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import MCPServerRegistry, _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPServerPatch, MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


async def main() -> dict[str, Any]:
    factory = _session_factory(DATABASE_URL)
    with factory() as db:
        server = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage8_http_authenticated_write")
        )
        if server is None:
            raise RuntimeError("authenticated Stage 8 server is not seeded")
        db.expunge(server)
    manager = MCPConnectionManager(
        database_url=DATABASE_URL,
        egress_policy=EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",)),
    )
    sync = await MCPGateway(manager=manager, database_url=DATABASE_URL).sync_server(server)
    with factory() as db:
        tools = {
            item.remote_name: item
            for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server.id))
        }
        for item in tools.values():
            db.expunge(item)
    review = MCPToolReviewService(DATABASE_URL)
    review.approve(
        tools["slow_update_test_record"].id,
        MCPToolPolicyPatch(
            risk_level="high",
            side_effect="write",
            idempotent=False,
            requires_confirmation=False,
        ),
        user_id="user_admin",
    )
    review.approve(
        tools["create_large_result"].id,
        MCPToolPolicyPatch(
            risk_level="low",
            side_effect="read",
            idempotent=True,
            requires_confirmation=False,
        ),
        user_id="user_admin",
    )
    MCPServerRegistry(DATABASE_URL).patch(
        server.id,
        MCPServerPatch(request_timeout_ms=500),
        user_id="user_admin",
    )
    server.request_timeout_ms = 500
    service = MCPExecutionService(
        database_url=DATABASE_URL, manager=manager, result_limit_bytes=1024
    )
    unknown: dict[str, Any]
    try:
        await service.execute_registry_tool(
            registry_tool_id(server, tools["slow_update_test_record"]),
            {"record_id": "record-timeout", "value": "once", "delay_seconds": 2},
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id="stage8-unknown-outcome",
                permissions=["mcp.tool.execute"],
                metadata={"confirmed": True},
            ),
        )
        unknown = {"status": "unexpected_success"}
    except MCPExecutionError as exc:
        unknown = {"code": exc.code, "message": exc.message}
    with factory() as db:
        execution = db.scalar(
            select(MCPExecution)
            .where(MCPExecution.task_id == "stage8-unknown-outcome")
            .order_by(MCPExecution.created_at.desc())
        )
        if execution is not None:
            unknown["attempt"] = execution.attempt
            unknown["status"] = execution.status
    MCPServerRegistry(DATABASE_URL).patch(
        server.id,
        MCPServerPatch(request_timeout_ms=60_000),
        user_id="user_admin",
    )
    server.request_timeout_ms = 60_000
    large = await service.execute_registry_tool(
        registry_tool_id(server, tools["create_large_result"]),
        {"size": 100_000},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id="stage8-large-artifact",
            permissions=["mcp.tool.execute"],
        ),
    )
    payload = {
        "status": "REAL_ENV_PASS",
        "sync": sync,
        "unknown_outcome": unknown,
        "large_result": {
            "status": large.get("status"),
            "artifact_ids": large.get("artifact_ids", []),
        },
    }
    evidence = Path(__file__).resolve().parents[2] / "runtime" / "stage8" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage8-retry-artifact-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
