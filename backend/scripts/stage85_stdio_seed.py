"""Seed and discover the real Stage 8.5 stdio catalog through mcp.local."""

from __future__ import annotations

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
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPToolPolicyPatch  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


def _seed() -> MCPServer:
    now = datetime.now(UTC)
    with _session_factory(DATABASE_URL)() as db:
        profile = db.get(MCPStdioProfile, "stage85_stdio_profile")
        if profile is None:
            profile = MCPStdioProfile(
                id="stage85_stdio_profile",
                name="Stage 8.5 approved stdio catalog",
                executable_ref=str(Path(sys.executable).resolve()),
                args_template_json=[
                    "-m",
                    "scripts.stage85_test_servers",
                    "--transport",
                    "stdio-catalog",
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
        server = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage85_stdio_catalog")
        )
        if server is None:
            server = MCPServer(
                id=f"mcp_server_{uuid4().hex[:24]}",
                server_key="stage85_stdio_catalog",
                name="Stage 8.5 stdio catalog",
                description="Real stdio catalog for worker recovery tests.",
                transport="stdio",
                stdio_profile_id=profile.id,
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
            db.add(server)
        else:
            server.enabled = True
            server.status = "unknown"
            server.stdio_profile_id = profile.id
            server.updated_at = now
        db.commit()
        db.refresh(server)
        db.expunge(server)
        return server


def _wait(result: Any) -> Any:
    return result.get(timeout=120)


def main() -> dict[str, Any]:
    server = _seed()
    sync = _wait(
        celery_app.send_task(
            "qcopilot.mcp.local.sync", args=[server.id], queue="mcp.local"
        )
    )
    with _session_factory(DATABASE_URL)() as db:
        tools = {
            item.remote_name: item
            for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server.id))
        }
        for item in tools.values():
            db.expunge(item)
    review = MCPToolReviewService(DATABASE_URL)
    for name, item in tools.items():
        if name in {"slow_write", "write_then_disconnect"}:
            policy = MCPToolPolicyPatch(
                risk_level="high", side_effect="write", idempotent=False, requires_confirmation=True
            )
        elif name in {"slow_read", "query_test_record"}:
            policy = MCPToolPolicyPatch(
                risk_level="low", side_effect="read", idempotent=True, requires_confirmation=False
            )
        else:
            continue
        review.approve(item.id, policy, user_id="user_admin")
    payload = {
        "status": "REAL_ENV_PASS",
        "server_id": server.id,
        "server_key": server.server_key,
        "sync": sync,
        "approved_tools": {
            name: registry_tool_id(server, item)
            for name, item in tools.items()
            if name in {"slow_read", "slow_write", "query_test_record", "write_then_disconnect"}
        },
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    main()
