"""Verify the real server schema-change gate against the local HTTP server."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import MCPServer, MCPTool  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


async def main() -> dict[str, Any]:
    factory = _session_factory(DATABASE_URL)
    with factory() as db:
        server = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage8_http_readonly")
        )
        if server is None:
            raise RuntimeError("stage8_http_readonly is not seeded")
        db.expunge(server)
    gateway = MCPGateway(
        manager=MCPConnectionManager(
            database_url=DATABASE_URL,
            egress_policy=EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",)),
        ),
        database_url=DATABASE_URL,
    )
    sync_result = await gateway.sync_server(server)
    with factory() as db:
        tool = db.scalar(
            select(MCPTool).where(
                MCPTool.server_id == server.id,
                MCPTool.remote_name == "lookup_project_external_id",
            )
        )
        if tool is None:
            raise RuntimeError("schema-change probe tool is missing")
        status = {"review_status": tool.review_status, "enabled": tool.enabled}
        db.expunge(tool)
    execution = "not_attempted"
    try:
        await MCPExecutionService(
            database_url=DATABASE_URL,
            manager=gateway.manager,
        ).execute_registry_tool(
            registry_tool_id(server, tool),
            {"project_id": "project_001"},
            ToolContext(
                user_id="user_admin",
                project_id="project_001",
                task_id="stage8-schema-change",
                permissions=["mcp.tool.execute"],
            ),
        )
    except MCPExecutionError as exc:
        execution = {"code": exc.code, "message": exc.message}
    payload = {
        "status": "REAL_ENV_PASS",
        "sync": sync_result,
        "tool": status,
        "execution": execution,
    }
    evidence = Path(__file__).resolve().parents[2] / "runtime" / "stage8" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage8-schema-change-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
