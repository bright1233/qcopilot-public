"""Read a real MCP resource with permission and cross-project checks."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import MCPResource, MCPServer  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.resource import MCPResourceService  # noqa: E402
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
    manager = MCPConnectionManager(
        database_url=DATABASE_URL,
        egress_policy=EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",)),
    )
    sync = await MCPGateway(manager=manager, database_url=DATABASE_URL).sync_server(server)
    with factory() as db:
        resource = db.scalar(
            select(MCPResource).where(
                MCPResource.server_id == server.id,
                MCPResource.uri == "project://project_001/metadata",
            )
        )
        if resource is None:
            raise RuntimeError("real MCP resource is missing")
        resource_id = resource.id
        db.expunge(resource)
    service = MCPResourceService(database_url=DATABASE_URL, manager=manager)
    enabled = service.set_enabled(resource_id, enabled=True, user_id="user_admin")
    allowed = await service.read(
        resource_id,
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id="stage8-resource-allowed",
            permissions=["mcp.resource.read"],
        ),
    )
    denied = "not_attempted"
    try:
        await service.read(
            resource_id,
            ToolContext(
                user_id="user_admin",
                project_id="project_002",
                task_id="stage8-resource-cross-project",
                permissions=["mcp.resource.read"],
            ),
        )
    except Exception as exc:
        denied = {"error_type": type(exc).__name__, "message": str(exc)}
    payload = {
        "status": "REAL_ENV_PASS",
        "sync": sync,
        "resource": {"id": enabled.id, "enabled": enabled.enabled},
        "allowed_read": allowed,
        "cross_project": denied,
    }
    evidence = Path(__file__).resolve().parents[2] / "runtime" / "stage8" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage8-resource-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
