from __future__ import annotations

from collections.abc import Iterable

from app.core.exceptions import PermissionDeniedError

MCP_MANAGE_PERMISSION = "mcp.manage"


def has_mcp_permission(granted: Iterable[str], required: str) -> bool:
    """Return whether a caller has a named permission or the admin wildcard."""

    permissions = {str(item) for item in granted}
    return "*" in permissions or required in permissions


def has_mcp_management_permission(granted: Iterable[str]) -> bool:
    """Return whether a caller may change MCP registry policy or resources."""

    return has_mcp_permission(granted, MCP_MANAGE_PERMISSION)


def require_mcp_management_permission(granted: Iterable[str]) -> None:
    if not has_mcp_management_permission(granted):
        raise PermissionDeniedError("MCP management permission is required")
