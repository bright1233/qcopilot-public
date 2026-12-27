from __future__ import annotations

import re
from dataclasses import dataclass

from app.db.models import MCPServer, MCPTool
from app.tools.schemas import ToolDefinition


def sanitize_remote_name(remote_name: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_]+", "_", remote_name).strip("_").lower()
    return value or "tool"


def registry_tool_id(server: MCPServer, tool: MCPTool) -> str:
    return f"mcp.{server.server_key}.{sanitize_remote_name(tool.remote_name)}"


@dataclass(frozen=True)
class MCPToolDefinitionMapper:
    def map(self, server: MCPServer, tool: MCPTool) -> ToolDefinition:
        tool_id = registry_tool_id(server, tool)
        return ToolDefinition(
            name=tool_id,
            display_name=tool.display_name or tool.remote_name,
            description=tool.description,
            category="mcp",
            input_schema=tool.input_schema_json,
            output_schema=tool.output_schema_json,
            risk_level=tool.risk_level,
            requires_confirmation=tool.requires_confirmation,
            allowed_modes=["auto", "mcp"],
            enabled=tool.enabled and tool.review_status == "approved",
            tags=["mcp", server.server_key, tool.review_status],
            side_effect=tool.side_effect,
            idempotent=tool.idempotent,
            source="mcp",
            server_id=server.id,
            mcp_tool_id=tool.id,
            remote_tool_name=tool.remote_name,
            schema_fingerprint=tool.schema_fingerprint,
            permissions=["mcp.tool.execute"],
            workflow_compatible=tool.workflow_compatible,
        )
