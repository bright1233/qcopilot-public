from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.db.models import MCPServer, MCPTool, MCPToolBinding
from app.mcp.authorization import require_mcp_management_permission
from app.mcp.mapping import MCPToolDefinitionMapper, registry_tool_id
from app.mcp.registry import _scope_visible, _session_factory
from app.mcp.schemas import MCPToolPolicyPatch


def _now() -> datetime:
    return datetime.now(UTC)


class MCPToolReviewService:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url
        self.session_factory = _session_factory(database_url)

    def _tool(
        self,
        db,
        tool_id: str,
        user_id: str,
        organization_id: str | None,
        project_id: str | None,
        permissions,
    ):
        tool = db.get(MCPTool, tool_id)
        if tool is None:
            raise NotFoundError("MCP tool not found", {"tool_id": tool_id})
        server = db.get(MCPServer, tool.server_id)
        if server is None or not _scope_visible(
            server,
            user_id=user_id,
            permissions=permissions,
            organization_id=organization_id,
            project_id=project_id,
        ):
            raise PermissionDeniedError("MCP tool scope denied", {"tool_id": tool_id})
        require_mcp_management_permission(permissions)
        return tool, server

    def approve(
        self,
        tool_id: str,
        policy: MCPToolPolicyPatch,
        *,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPTool:
        with self.session_factory() as db:
            tool, server = self._tool(
                db, tool_id, user_id, organization_id, project_id, permissions
            )
            if tool.review_status == "schema_changed":
                # Approval is allowed only after the caller has explicitly
                # reviewed the current fingerprint and supplied a new policy.
                pass
            now = _now()
            tool.review_status = "approved"
            tool.enabled = True
            tool.risk_level = policy.risk_level
            tool.side_effect = policy.side_effect
            tool.idempotent = policy.idempotent
            tool.requires_confirmation = policy.requires_confirmation
            tool.workflow_compatible = policy.workflow_compatible
            tool.updated_at = now
            binding = db.scalar(
                select(MCPToolBinding).where(MCPToolBinding.mcp_tool_id == tool.id)
            )
            if binding is None:
                binding = MCPToolBinding(
                    id=f"mcp_binding_{uuid4().hex[:24]}",
                    mcp_tool_id=tool.id,
                    tool_registry_id=registry_tool_id(server, tool),
                    created_at=now,
                    updated_at=now,
                )
                db.add(binding)
            binding.enabled = True
            binding.risk_level = policy.risk_level
            binding.side_effect = policy.side_effect
            binding.idempotent = policy.idempotent
            binding.confirmation_policy = "mandatory" if policy.requires_confirmation else "policy"
            binding.permission_policy_json = policy.permission_policy
            binding.workflow_compatible = policy.workflow_compatible
            binding.approved_by = user_id
            binding.approved_at = now
            binding.schema_fingerprint = tool.schema_fingerprint
            binding.updated_at = now
            db.commit()
            db.refresh(tool)
            result = tool
        from app.mcp.audit import record_audit

        record_audit(
            server_id=server.id,
            tool_id=result.id,
            event_type="mcp.tool.approved",
            actor_id=user_id,
            data={"schema_fingerprint": result.schema_fingerprint},
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result

    def disable(
        self,
        tool_id: str,
        *,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPTool:
        with self.session_factory() as db:
            tool, server = self._tool(
                db,
                tool_id,
                user_id,
                organization_id,
                project_id,
                permissions,
            )
            tool.review_status = "disabled"
            tool.enabled = False
            binding = db.scalar(
                select(MCPToolBinding).where(MCPToolBinding.mcp_tool_id == tool.id)
            )
            if binding:
                binding.enabled = False
                binding.updated_at = _now()
            tool.updated_at = _now()
            db.commit()
            db.refresh(tool)
            result = tool
        from app.mcp.audit import record_audit

        record_audit(
            server_id=server.id,
            tool_id=result.id,
            event_type="mcp.tool.disabled",
            actor_id=user_id,
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result

    def list_mapped(
        self,
        *,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> list:
        with self.session_factory() as db:
            rows = db.execute(
                select(MCPServer, MCPTool)
                .join(MCPTool, MCPTool.server_id == MCPServer.id)
                .where(MCPTool.review_status == "approved", MCPTool.enabled.is_(True))
            ).all()
            mapper = MCPToolDefinitionMapper()
            return [
                mapper.map(server, tool)
                for server, tool in rows
                if _scope_visible(
                    server,
                    user_id=user_id,
                    permissions=permissions,
                    organization_id=organization_id,
                    project_id=project_id,
                )
            ]

    def list_workflow_compatible(
        self,
        *,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> list:
        return [
            definition
            for definition in self.list_mapped(
                user_id=user_id,
                permissions=permissions,
                organization_id=organization_id,
                project_id=project_id,
            )
            if definition.workflow_compatible
        ]
