"""Record the real Stage 8.5 OAuth scope decision and fail-closed probe."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models  # noqa: E402,F401
from app.db.models import MCPServer  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


def _seed() -> MCPServer:
    now = datetime.now(UTC)
    factory = _session_factory(DATABASE_URL)
    with factory() as db:
        item = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage85_oauth_deferred")
        )
        if item is None:
            item = MCPServer(
                id=f"mcp_server_{uuid4().hex[:24]}",
                server_key="stage85_oauth_deferred",
                name="Stage 8.5 OAuth deferred probe",
                description="Scope probe only; OAuth is not production enabled in V1.",
                transport="streamable_http",
                endpoint="http://127.0.0.1:8766/mcp",
                address="http://127.0.0.1:8766/mcp",
                scope_type="system",
                auth_type="oauth2",
                credential_ref="stage85_oauth_not_configured",
                status="unknown",
                enabled=True,
                trust_level="untrusted",
                risk_level="medium",
                created_by="user_admin",
                created_at=now,
                updated_at=now,
            )
            db.add(item)
        else:
            item.enabled = True
            item.status = "unknown"
            item.auth_type = "oauth2"
            item.updated_at = now
        db.commit()
        db.refresh(item)
        db.expunge(item)
        return item


async def main() -> dict:
    server = _seed()
    manager = MCPConnectionManager(
        database_url=DATABASE_URL,
        egress_policy=EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",)),
    )
    gateway = MCPGateway(manager=manager, database_url=DATABASE_URL)
    probe = await gateway.test_connection(server)
    payload = {
        "status": "REAL_ENV_PASS"
        if probe.status == "failed" and probe.error_code == "MCP_AUTH_REQUIRED"
        else "REAL_ENV_FAIL",
        "decision": "DEFERRED_BY_SCOPE",
        "schema_retained": True,
        "runtime_status": "deferred / unsupported",
        "production_oauth_enabled": False,
        "supported_v1_auth_types": ["none", "bearer", "api_key_header"],
        "oauth2_probe": {
            "status": probe.status,
            "reachable": probe.reachable,
            "error_code": probe.error_code,
            "secret_values_recorded": False,
        },
        "fail_closed": True,
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage85-auth-scope.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    asyncio.run(main())
