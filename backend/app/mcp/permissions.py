from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.db.models import MCPPermission, MCPServer, MCPTool, MCPToolBinding
from app.mcp.audit import record_audit
from app.mcp.authorization import require_mcp_management_permission
from app.mcp.registry import _scope_visible, _session_factory
from app.mcp.schemas import MCPPermissionPatch, MCPPermissionRead


def _now() -> datetime:
    return datetime.now(UTC)


class MCPPermissionService:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url
        self.session_factory = _session_factory(database_url)

    @staticmethod
    def _read(
        row: tuple[MCPPermission, MCPServer | None, MCPTool | None, MCPToolBinding | None],
    ) -> MCPPermissionRead:
        permission, server, tool, binding = row
        return MCPPermissionRead(
            id=permission.id,
            server_id=permission.server_id,
            mcp_tool_id=permission.mcp_tool_id,
            server_name=server.name if server else None,
            tool_name=tool.remote_name if tool else None,
            subject_type=permission.subject_type,
            subject_id=permission.subject_id,
            scope_type=permission.scope_type,
            organization_id=permission.organization_id,
            project_id=permission.project_id,
            actions=list(permission.actions_json or []),
            enabled=permission.enabled,
            risk_level=binding.risk_level if binding else (tool.risk_level if tool else None),
            review_status=tool.review_status if tool else None,
            schema_fingerprint=(
                binding.schema_fingerprint
                if binding
                else tool.schema_fingerprint
                if tool
                else None
            ),
            expires_at=binding.expires_at if binding else None,
            updated_at=permission.updated_at,
        )

    def list(
        self,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> list[MCPPermissionRead]:
        with self.session_factory() as db:
            rows = db.execute(
                select(MCPPermission, MCPServer, MCPTool, MCPToolBinding)
                .outerjoin(MCPServer, MCPServer.id == MCPPermission.server_id)
                .outerjoin(MCPTool, MCPTool.id == MCPPermission.mcp_tool_id)
                .outerjoin(MCPToolBinding, MCPToolBinding.mcp_tool_id == MCPPermission.mcp_tool_id)
                .order_by(MCPPermission.updated_at.desc())
            ).all()
            visible: list[MCPPermissionRead] = []
            for row in rows:
                permission, server, _, _ = row
                if permission.project_id and permission.project_id != project_id:
                    continue
                if permission.organization_id and permission.organization_id != organization_id:
                    continue
                if server and not _scope_visible(
                    server,
                    user_id=user_id,
                    permissions=permissions,
                    organization_id=organization_id,
                    project_id=project_id,
                ):
                    continue
                visible.append(self._read(row))
            return visible

    def update(
        self,
        permission_id: str,
        patch: MCPPermissionPatch,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPPermissionRead:
        require_mcp_management_permission(permissions)
        with self.session_factory() as db:
            row = db.execute(
                select(MCPPermission, MCPServer, MCPTool, MCPToolBinding)
                .outerjoin(MCPServer, MCPServer.id == MCPPermission.server_id)
                .outerjoin(MCPTool, MCPTool.id == MCPPermission.mcp_tool_id)
                .outerjoin(MCPToolBinding, MCPToolBinding.mcp_tool_id == MCPPermission.mcp_tool_id)
                .where(MCPPermission.id == permission_id)
            ).first()
            if row is None:
                raise NotFoundError("MCP permission not found", {"permission_id": permission_id})
            permission, server, tool, binding = row
            if permission.project_id and permission.project_id != project_id:
                raise PermissionDeniedError("MCP permission project scope denied")
            if permission.organization_id and permission.organization_id != organization_id:
                raise PermissionDeniedError("MCP permission organization scope denied")
            if patch.enabled is not None:
                permission.enabled = patch.enabled
            if patch.actions is not None:
                permission.actions_json = list(
                    dict.fromkeys(
                        action.strip() for action in patch.actions if action.strip()
                    )
                )
            permission.updated_at = _now()
            db.commit()
            db.refresh(permission)
            result = self._read((permission, server, tool, binding))

        record_audit(
            server_id=permission.server_id,
            tool_id=permission.mcp_tool_id,
            event_type="mcp.permission.updated",
            actor_id=user_id,
            data={
                "permission_id": permission.id,
                "enabled": permission.enabled,
                "actions": permission.actions_json,
                "schema_fingerprint": result.schema_fingerprint,
            },
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result
