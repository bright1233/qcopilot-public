"""Stage 8 MCP Gateway domain package.

The package owns external MCP provider concerns only.  Agent execution still
enters through the existing QCopilot ToolRegistry.
"""

from app.mcp.registry import MCPServerRegistry
from app.mcp.security import schema_fingerprint

__all__ = ["MCPServerRegistry", "schema_fingerprint"]
