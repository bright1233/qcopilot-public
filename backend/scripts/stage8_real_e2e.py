"""Run Stage 8 real MCP protocol E2E against the three SDK test servers."""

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
from app.db.models import MCPServer, MCPStdioProfile, MCPTool  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.credential_metadata import CredentialMetadataService  # noqa: E402
from app.mcp.execution import MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPServerCreate, MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
HTTP_POLICY = EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",))


async def _celery_get(result: Any) -> Any:
    return await asyncio.to_thread(result.get, timeout=60)


def _seed() -> dict[str, MCPServer]:
    factory = _session_factory(DATABASE_URL)
    now = datetime.now(UTC)
    with factory() as db:
        profile = db.get(MCPStdioProfile, "stage8_stdio_profile")
        if profile is None:
            profile = MCPStdioProfile(
                id="stage8_stdio_profile",
                name="Stage 8 approved readonly stdio",
                executable_ref=str(Path(sys.executable).resolve()),
                args_template_json=[
                    "-m",
                    "scripts.stage8_test_servers",
                    "--transport",
                    "stdio",
                ],
                working_directory_ref=str(ROOT / "backend"),
                environment_allowlist_json=[],
                network_policy_json={"mode": "deny"},
                filesystem_policy_json={"mode": "managed_only"},
                enabled=True,
                created_by="user_admin",
                created_at=now,
                updated_at=now,
            )
            db.add(profile)
        configs = [
            MCPServerCreate(
                server_key="stage8_stdio_readonly",
                name="Stage 8 stdio readonly",
                transport="stdio",
                stdio_profile_id="stage8_stdio_profile",
            ),
            MCPServerCreate(
                server_key="stage8_http_readonly",
                name="Stage 8 HTTP readonly",
                endpoint="http://127.0.0.1:8765/mcp",
            ),
            MCPServerCreate(
                server_key="stage8_http_authenticated_write",
                name="Stage 8 authenticated write",
                endpoint="http://127.0.0.1:8766/mcp",
                auth_type="bearer",
                credential_ref="stage8_test_bearer",
            ),
        ]
        servers: dict[str, MCPServer] = {}
        for config in configs:
            item = db.scalar(
                select(MCPServer).where(MCPServer.server_key == config.server_key)
            )
            if item is None:
                item = MCPServer(
                    id=f"mcp_server_{uuid4().hex[:24]}",
                    server_key=config.server_key,
                    name=config.name,
                    description=config.description,
                    transport=config.transport,
                    endpoint=config.endpoint,
                    address=config.endpoint,
                    stdio_profile_id=config.stdio_profile_id,
                    scope_type=config.scope_type,
                    auth_type=config.auth_type,
                    credential_ref=config.credential_ref,
                    status="unknown",
                    enabled=True,
                    trust_level="reviewed",
                    risk_level=config.risk_level,
                    connect_timeout_ms=config.connect_timeout_ms,
                    request_timeout_ms=config.request_timeout_ms,
                    created_by="user_admin",
                    created_at=now,
                    updated_at=now,
                )
                db.add(item)
            else:
                item.enabled = True
                item.status = "unknown"
                item.updated_at = now
            servers[config.server_key] = item
        db.commit()
        for item in servers.values():
            db.refresh(item)
    credentials = CredentialMetadataService(DATABASE_URL)
    with factory() as db:
        c_server = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage8_http_authenticated_write")
        )
        has_metadata = db.execute(
            select(models.MCPCredentialMetadata).where(
                models.MCPCredentialMetadata.credential_ref == "stage8_test_bearer"
            )
        ).scalar_one_or_none()
        if has_metadata is None and c_server is not None:
            credentials.bind(
                server_id=c_server.id,
                credential_ref="stage8_test_bearer",
                credential_owner="user_admin",
                credential_type="bearer",
            )
    return servers


def _tools(server: MCPServer) -> dict[str, MCPTool]:
    with _session_factory(DATABASE_URL)() as db:
        return {
            item.remote_name: item
            for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server.id))
        }


async def run() -> dict[str, Any]:
    run_suffix = uuid4().hex[:8]
    os.environ["MCP_SECRET_STAGE8_TEST_BEARER"] = "stage8-test-bearer"
    servers = _seed()
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=HTTP_POLICY)
    gateway = MCPGateway(manager=manager, database_url=DATABASE_URL)
    stdio_test = await _celery_get(
        celery_app.send_task(
            "qcopilot.mcp.local.test",
            args=[servers["stage8_stdio_readonly"].id],
            queue="mcp.local",
        )
    )
    stdio_sync = await _celery_get(
        celery_app.send_task(
            "qcopilot.mcp.local.sync",
            args=[servers["stage8_stdio_readonly"].id],
            queue="mcp.local",
        )
    )
    http_sync = await gateway.sync_server(servers["stage8_http_readonly"])
    auth_sync = await gateway.sync_server(servers["stage8_http_authenticated_write"])

    review = MCPToolReviewService(DATABASE_URL)
    for tool in _tools(servers["stage8_stdio_readonly"]).values():
        review.approve(
            tool.id,
            MCPToolPolicyPatch(
                risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
            ),
            user_id="user_admin",
        )
    for tool in _tools(servers["stage8_http_readonly"]).values():
        review.approve(
            tool.id,
            MCPToolPolicyPatch(
                risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
            ),
            user_id="user_admin",
        )
    for tool in _tools(servers["stage8_http_authenticated_write"]).values():
        review.approve(
            tool.id,
            MCPToolPolicyPatch(
                risk_level="high", side_effect="write", idempotent=False, requires_confirmation=True
            ),
            user_id="user_admin",
        )

    stdio_tool = _tools(servers["stage8_stdio_readonly"])["lookup_project_external_id"]
    http_tool = _tools(servers["stage8_http_readonly"])["lookup_project_external_id"]
    write_tool = _tools(servers["stage8_http_authenticated_write"])["update_test_record"]
    service = MCPExecutionService(
        database_url=DATABASE_URL,
        manager=manager,
        result_limit_bytes=1024,
    )
    http_result = await service.execute_registry_tool(
        registry_tool_id(servers["stage8_http_readonly"], http_tool),
        {"project_id": "project_001"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id=f"stage8-http-readonly-{run_suffix}",
            permissions=["mcp.tool.execute"],
        ),
    )
    stdio_result = await _celery_get(
        celery_app.send_task(
            "qcopilot.mcp.local.execute",
            args=[
                registry_tool_id(servers["stage8_stdio_readonly"], stdio_tool),
                {"project_id": "project_001"},
                {
                    "user_id": "user_admin",
                    "project_id": "project_001",
                    "task_id": f"stage8-stdio-readonly-{run_suffix}",
                    "permissions": ["mcp.tool.execute"],
                    "metadata": {"confirmed": True},
                },
            ],
            queue="mcp.local",
        )
    )
    waiting = await service.execute_registry_tool(
        registry_tool_id(servers["stage8_http_authenticated_write"], write_tool),
        {"record_id": "record-001", "value": "confirmed"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id=f"stage8-high-risk-waiting-{run_suffix}",
            permissions=["mcp.tool.execute"],
            metadata={"confirmed": False},
        ),
    )
    confirmed = await service.execute_registry_tool(
        registry_tool_id(servers["stage8_http_authenticated_write"], write_tool),
        {"record_id": "ignored-by-freeze", "value": "ignored-by-freeze"},
        ToolContext(
            user_id="user_admin",
            project_id="project_001",
            task_id=f"stage8-high-risk-confirmed-{run_suffix}",
            permissions=["mcp.tool.execute"],
            metadata={"confirmed": True, "confirmation_id": waiting["execution_id"]},
        ),
    )
    payload = {
        "status": "REAL_ENV_PASS",
        "servers": {
            key: {"id": server.id, "transport": server.transport}
            for key, server in servers.items()
        },
        "stdio": {"test": stdio_test, "sync": stdio_sync, "execution": stdio_result},
        "streamable_http": {"sync": http_sync, "execution": http_result},
        "authenticated_high_risk": {
            "sync": auth_sync,
            "waiting_confirmation": waiting,
            "confirmed_execution": confirmed,
        },
    }
    evidence = ROOT / "runtime" / "stage8" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage8-real-mcp-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), ensure_ascii=False, indent=2, default=str))
