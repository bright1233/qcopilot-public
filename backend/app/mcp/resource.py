from __future__ import annotations

import base64
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import AnyUrl
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.db.models import MCPEvent, MCPResource, MCPServer
from app.mcp.authorization import has_mcp_permission, require_mcp_management_permission
from app.mcp.connection import MCPConnectionContext, MCPConnectionError, MCPConnectionManager
from app.mcp.registry import _scope_visible, _session_factory
from app.mcp.security import redact
from app.tools.schemas import ToolContext
from app.workflow.artifacts import ArtifactStore


def _now() -> datetime:
    return datetime.now(UTC)


def _store(config: Settings | None = None) -> ArtifactStore:
    runtime_settings = config or get_settings()
    root = (
        Path(runtime_settings.workflow_artifact_root)
        if runtime_settings.workflow_artifact_root
        else Path(__file__).resolve().parents[3] / "runtime" / "mcp-artifacts"
    )
    return ArtifactStore(root)


class MCPResourceService:
    def __init__(
        self,
        database_url: str | None = None,
        manager: MCPConnectionManager | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = _session_factory(database_url, settings=self.settings)
        self.manager = manager or MCPConnectionManager(
            database_url=database_url, settings=self.settings
        )

    def set_enabled(
        self,
        resource_id: str,
        *,
        enabled: bool,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPResource:
        require_mcp_management_permission(permissions)
        with self.session_factory() as db:
            row = db.execute(
                select(MCPServer, MCPResource)
                .join(MCPResource, MCPResource.server_id == MCPServer.id)
                .where(MCPResource.id == resource_id)
            ).first()
            if row is None:
                raise NotFoundError("MCP resource not found", {"resource_id": resource_id})
            server, item = row
            if not _scope_visible(
                server,
                user_id=user_id,
                permissions=permissions,
                organization_id=organization_id,
                project_id=project_id,
            ):
                raise PermissionDeniedError("MCP resource scope denied")
            item.enabled = enabled
            item.updated_at = _now()
            db.commit()
            db.refresh(item)
            return item

    def list(self, server_id: str, context: ToolContext) -> list[dict[str, Any]]:
        if not has_mcp_permission(context.permissions, "mcp.resource.read"):
            raise PermissionDeniedError("MCP resource read permission is required")
        with self.session_factory() as db:
            server = db.get(MCPServer, server_id)
            if server is None:
                raise NotFoundError("MCP server not found", {"server_id": server_id})
            if not _scope_visible(
                server,
                user_id=context.user_id or "",
                permissions=context.permissions,
                organization_id=context.metadata.get("organization_id"),
                project_id=context.project_id,
            ):
                raise PermissionDeniedError("MCP resource scope denied")
            return [
                {
                    "id": item.id,
                    "uri": item.uri,
                    "name": item.name,
                    "description": item.description,
                    "mime_type": item.mime_type,
                    "enabled": item.enabled,
                    "fingerprint": item.fingerprint,
                }
                for item in db.scalars(
                    select(MCPResource)
                    .where(MCPResource.server_id == server_id)
                    .order_by(MCPResource.uri)
                )
            ]

    async def read(self, resource_id: str, context: ToolContext) -> dict[str, Any]:
        if not has_mcp_permission(context.permissions, "mcp.resource.read"):
            raise PermissionDeniedError("MCP resource read permission is required")
        if not context.project_id:
            raise PermissionDeniedError("MCP resource read requires project scope")
        with self.session_factory() as db:
            row = db.execute(
                select(MCPServer, MCPResource)
                .join(MCPResource, MCPResource.server_id == MCPServer.id)
                .where(MCPResource.id == resource_id)
            ).first()
            if row is None:
                raise NotFoundError("MCP resource not found", {"resource_id": resource_id})
            server, resource = row
            if not _scope_visible(
                server,
                user_id=context.user_id or "",
                permissions=context.permissions,
                organization_id=context.metadata.get("organization_id"),
                project_id=context.project_id,
            ):
                raise PermissionDeniedError("MCP resource scope denied")
            if not server.enabled or not resource.enabled:
                raise PermissionDeniedError("MCP resource is not approved")
            if context.project_id not in resource.uri and "project://" in resource.uri:
                raise PermissionDeniedError("MCP resource project scope denied")
            server_id = server.id
            uri = resource.uri

        try:
            async with self.manager.open(
                server,
                context=MCPConnectionContext(
                    user_id=context.user_id or "",
                    organization_id=context.metadata.get("organization_id"),
                    project_id=context.project_id,
                    direct_stdio_worker=bool(
                        context.metadata.get("mcp_direct_stdio_worker", False)
                    ),
                ),
            ) as (session, _initialize):
                result = await session.read_resource(AnyUrl(uri))
        except MCPConnectionError:
            raise
        except Exception as exc:
            raise MCPConnectionError(
                "MCP_RESOURCE_READ_FAILED", "MCP resource read failed"
            ) from exc

        contents = result.model_dump(mode="json", by_alias=True).get("contents") or []
        text_parts: list[str] = []
        artifacts: list[str] = []
        total_bytes = 0
        store = _store(self.settings)
        for index, content in enumerate(contents):
            if content.get("text") is not None:
                raw = str(content.get("text") or "").encode("utf-8")
                total_bytes += len(raw)
                if total_bytes <= self.settings.mcp_resource_max_bytes:
                    text_parts.append(raw.decode("utf-8", errors="replace"))
                else:
                    artifact = store.put_bytes(
                        raw,
                        project_id=context.project_id,
                        workflow_run_id=f"mcp_resource_{resource_id}",
                        node_run_id=f"resource_{index}",
                        artifact_type="mcp_resource",
                        file_format="txt",
                        temporary=True,
                        provenance={
                            "source": "external_mcp",
                            "server_id": server_id,
                            "resource_id": resource_id,
                            "uri": uri,
                        },
                    )
                    artifacts.append(artifact.ref.id)
            elif content.get("blob"):
                raw = base64.b64decode(content["blob"])
                total_bytes += len(raw)
                artifact = store.put_bytes(
                    raw,
                    project_id=context.project_id,
                    workflow_run_id=f"mcp_resource_{resource_id}",
                    node_run_id=f"resource_{index}",
                    artifact_type="mcp_resource",
                    file_format="bin",
                    temporary=True,
                    provenance={
                        "source": "external_mcp",
                        "server_id": server_id,
                        "resource_id": resource_id,
                        "uri": uri,
                    },
                )
                artifacts.append(artifact.ref.id)
        summary = {
            "status": "completed",
            "resource_id": resource_id,
            "uri": uri,
            "external_source": True,
            "text": "\n".join(text_parts) if text_parts else None,
            "artifact_ids": artifacts,
            "size_bytes": total_bytes,
        }
        with self.session_factory() as db:
            next_sequence = db.scalar(
                select(func.max(MCPEvent.sequence)).where(
                    MCPEvent.server_id == server_id,
                    MCPEvent.event_type == "mcp.resource.read",
                )
            ) or 0
            db.add(
                MCPEvent(
                    id=f"mcp_event_{uuid4().hex[:24]}",
                    server_id=server_id,
                    task_id=context.task_id,
                    sequence=int(next_sequence) + 1,
                    event_type="mcp.resource.read",
                    data_json=redact(summary),
                    created_at=_now(),
                )
            )
            db.commit()
        return summary
