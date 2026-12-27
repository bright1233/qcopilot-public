from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import MCPPrompt, MCPResource, MCPServer, MCPTool, MCPToolBinding
from app.mcp.registry import _session_factory
from app.mcp.security import canonical_json, schema_fingerprint


def _now() -> datetime:
    return datetime.now(UTC)


def _id(prefix: str, server_id: str, name: str) -> str:
    digest = hashlib.sha256(f"{server_id}:{name}".encode()).hexdigest()[:24]
    return f"{prefix}_{digest}"


def snapshot_fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _tool_schema(item: dict[str, Any], name: str) -> dict[str, Any]:
    value = item.get(name) or item.get(name[0].lower() + name[1:]) or {}
    return value if isinstance(value, dict) else {}


def persist_tools(db: Session, server: MCPServer, raw_tools: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    now = _now()
    for raw in raw_tools:
        remote_name = str(raw.get("name") or "").strip()
        if not remote_name:
            continue
        seen.add(remote_name)
        input_schema = _tool_schema(raw, "inputSchema")
        output_schema = _tool_schema(raw, "outputSchema")
        fingerprint = schema_fingerprint(remote_name, input_schema, output_schema)
        item = db.scalar(
            select(MCPTool).where(
                MCPTool.server_id == server.id,
                MCPTool.remote_name == remote_name,
            )
        )
        if item is None:
            item = MCPTool(
                id=_id("mcp_tool", server.id, remote_name),
                server_id=server.id,
                remote_name=remote_name,
                display_name=str(raw.get("title") or remote_name),
                description=str(raw.get("description") or ""),
                input_schema_json=input_schema,
                output_schema_json=output_schema,
                remote_annotations_json=raw.get("annotations") or {},
                schema_fingerprint=fingerprint,
                enabled=False,
                review_status="pending_review",
                risk_level="medium",
                side_effect="unknown",
                idempotent=False,
                requires_confirmation=True,
                workflow_compatible=False,
                last_seen_at=now,
                created_at=now,
                updated_at=now,
            )
            db.add(item)
            continue
        if item.schema_fingerprint != fingerprint:
            item.review_status = "schema_changed"
            item.enabled = False
            for binding in db.scalars(
                select(MCPToolBinding).where(MCPToolBinding.mcp_tool_id == item.id)
            ):
                binding.enabled = False
                binding.updated_at = now
        item.display_name = str(raw.get("title") or remote_name)
        item.description = str(raw.get("description") or "")
        item.input_schema_json = input_schema
        item.output_schema_json = output_schema
        item.remote_annotations_json = raw.get("annotations") or {}
        item.schema_fingerprint = fingerprint
        item.last_seen_at = now
        item.updated_at = now
        if item.review_status == "remote_missing":
            item.review_status = "pending_review"
    for item in db.scalars(select(MCPTool).where(MCPTool.server_id == server.id)):
        if item.remote_name not in seen:
            item.review_status = "remote_missing"
            item.enabled = False
            item.updated_at = now


def persist_resources(db: Session, server: MCPServer, raw_resources: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    now = _now()
    for raw in raw_resources:
        uri = str(raw.get("uri") or "").strip()
        if not uri:
            continue
        seen.add(uri)
        fingerprint = hashlib.sha256(canonical_json(raw).encode("utf-8")).hexdigest()
        item = db.scalar(
            select(MCPResource).where(MCPResource.server_id == server.id, MCPResource.uri == uri)
        )
        if item is None:
            db.add(
                MCPResource(
                    id=_id("mcp_resource", server.id, uri),
                    server_id=server.id,
                    uri=uri,
                    name=str(raw.get("name") or uri),
                    description=str(raw.get("description") or ""),
                    mime_type=raw.get("mimeType"),
                    fingerprint=fingerprint,
                    enabled=False,
                    permission_json={},
                    last_seen_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            continue
        item.name = str(raw.get("name") or uri)
        item.description = str(raw.get("description") or "")
        item.mime_type = raw.get("mimeType")
        item.fingerprint = fingerprint
        item.last_seen_at = now
        item.updated_at = now
    for item in db.scalars(select(MCPResource).where(MCPResource.server_id == server.id)):
        if item.uri not in seen:
            item.enabled = False
            item.updated_at = now


def persist_prompts(db: Session, server: MCPServer, raw_prompts: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    now = _now()
    for raw in raw_prompts:
        remote_name = str(raw.get("name") or "").strip()
        if not remote_name:
            continue
        seen.add(remote_name)
        fingerprint = hashlib.sha256(canonical_json(raw).encode("utf-8")).hexdigest()
        item = db.scalar(
            select(MCPPrompt).where(
                MCPPrompt.server_id == server.id,
                MCPPrompt.remote_name == remote_name,
            )
        )
        if item is None:
            db.add(
                MCPPrompt(
                    id=_id("mcp_prompt", server.id, remote_name),
                    server_id=server.id,
                    remote_name=remote_name,
                    description=str(raw.get("description") or ""),
                    arguments_json=raw.get("arguments") or [],
                    fingerprint=fingerprint,
                    enabled=False,
                    auto_injection=False,
                    last_seen_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            continue
        item.description = str(raw.get("description") or "")
        item.arguments_json = raw.get("arguments") or []
        item.fingerprint = fingerprint
        item.last_seen_at = now
        item.updated_at = now
    for item in db.scalars(select(MCPPrompt).where(MCPPrompt.server_id == server.id)):
        if item.remote_name not in seen:
            item.enabled = False
            item.updated_at = now


def list_persisted_tools(server_id: str, database_url: str | None = None) -> list[dict[str, Any]]:
    factory = _session_factory(database_url)
    with factory() as db:
        items = list(
            db.scalars(
                select(MCPTool)
                .where(MCPTool.server_id == server_id)
                .order_by(MCPTool.remote_name)
            )
        )
        return [
            {
                "id": item.id,
                "server_id": item.server_id,
                "remote_name": item.remote_name,
                "display_name": item.display_name,
                "description": item.description,
                "input_schema": item.input_schema_json,
                "output_schema": item.output_schema_json,
                "schema_fingerprint": item.schema_fingerprint,
                "review_status": item.review_status,
                "enabled": item.enabled,
                "risk_level": item.risk_level,
                "side_effect": item.side_effect,
                "idempotent": item.idempotent,
                "requires_confirmation": item.requires_confirmation,
                "workflow_compatible": item.workflow_compatible,
            }
            for item in items
        ]
