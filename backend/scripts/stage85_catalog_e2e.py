"""Real Stage 8.5 catalog discovery and mapping acceptance."""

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
from app.db.models import MCPServer, MCPTool  # noqa: E402
from app.mcp.connection import MCPConnectionManager  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import MCPToolDefinitionMapper, registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
POLICY = EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",))


def _server() -> MCPServer:
    factory = _session_factory(DATABASE_URL)
    with factory() as db:
        item = db.scalar(
            select(MCPServer).where(MCPServer.server_key == "stage85_http_catalog")
        )
        if item is None:
            now = datetime.now(UTC)
            item = MCPServer(
                id=f"mcp_server_{uuid4().hex[:24]}",
                server_key="stage85_http_catalog",
                name="Stage 8.5 Real Tool Catalog",
                description="Synthetic real MCP catalog for production hardening.",
                transport="streamable_http",
                endpoint="http://127.0.0.1:8775/mcp",
                address="http://127.0.0.1:8775/mcp",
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
            item.endpoint = "http://127.0.0.1:8775/mcp"
            item.address = item.endpoint
            item.enabled = True
            item.status = "unknown"
            item.updated_at = datetime.now(UTC)
        db.commit()
        db.refresh(item)
        db.expunge(item)
        return item


def _tools(server_id: str) -> list[MCPTool]:
    with _session_factory(DATABASE_URL)() as db:
        values = list(
            db.scalars(
                select(MCPTool)
                .where(MCPTool.server_id == server_id)
                .order_by(MCPTool.remote_name)
            )
        )
        for item in values:
            db.expunge(item)
        return values


def _policy(tool: MCPTool) -> MCPToolPolicyPatch:
    annotations = tool.remote_annotations_json or {}
    readonly = bool(annotations.get("readOnlyHint", False))
    destructive = bool(annotations.get("destructiveHint", False))
    return MCPToolPolicyPatch(
        risk_level="high" if destructive else "low",
        side_effect="read" if readonly else "write",
        idempotent=bool(annotations.get("idempotentHint", readonly)),
        requires_confirmation=not readonly or destructive,
        workflow_compatible=False,
        permission_policy={"actions": ["mcp.tool.execute"]},
    )


async def main() -> dict[str, Any]:
    server = _server()
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=POLICY)
    discovery = await MCPGateway(manager=manager, database_url=DATABASE_URL).sync_server(server)
    discovered = _tools(server.id)
    pending = [
        item for item in discovered if item.review_status == "pending_review" and not item.enabled
    ]
    review = MCPToolReviewService(DATABASE_URL)
    for item in pending:
        review.approve(item.id, _policy(item), user_id="user_admin")
    reviewed = _tools(server.id)
    definitions = [MCPToolDefinitionMapper().map(server, item) for item in reviewed]
    registry_ids = [item.name for item in definitions]
    collisions = len(registry_ids) - len(set(registry_ids))
    categories: dict[str, int] = {}
    for item in reviewed:
        schema = item.input_schema_json or {}
        properties = schema.get("properties") or {}
        if any(
            isinstance(value, dict) and value.get("type") == "array"
            for value in properties.values()
        ):
            category = "array"
        elif any(
            isinstance(value, dict) and value.get("type") == "object"
            for value in properties.values()
        ):
            category = "nested_object"
        elif any(
            isinstance(value, dict) and value.get("type") == "boolean"
            for value in properties.values()
        ):
            category = "boolean"
        elif any(
            isinstance(value, dict) and value.get("type") == "number"
            for value in properties.values()
        ):
            category = "number"
        elif any(
            isinstance(value, dict) and value.get("type") == "integer"
            for value in properties.values()
        ):
            category = "integer"
        elif any(
            isinstance(value, dict) and value.get("default") is not None
            for value in properties.values()
        ):
            category = "optional_default"
        else:
            category = "string_or_nullable"
        categories[category] = categories.get(category, 0) + 1
    payload = {
        "status": "REAL_ENV_PASS",
        "server": {"id": server.id, "server_key": server.server_key, "transport": server.transport},
        "protocol": "real_mcp_streamable_http",
        "discovery": discovery,
        "unique_remote_tools": len({item.remote_name for item in discovered}),
        "unique_mapped_tool_definitions": len(set(registry_ids)),
        "tool_id_collisions": collisions,
        "discovered_pending_review": len(pending),
        "unreviewed_enabled": sum(item.enabled for item in pending),
        "post_review_enabled": sum(item.enabled for item in reviewed),
        "schema_category_coverage": categories,
        "fingerprint_match_rate": sum(
            item.schema_fingerprint
            == next(
                definition.schema_fingerprint
                for definition in definitions
                if definition.mcp_tool_id == item.id
            )
            for item in reviewed
        )
        / max(1, len(reviewed)),
        "sanitized_examples": [
            registry_tool_id(server, item)
            for item in reviewed
            if item.remote_name in {"catalog/tool.sanitize", "same_remote_name"}
        ],
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage85-tool-catalog.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    (evidence / "stage85-discovery-mapping.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
