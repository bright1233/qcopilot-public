from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.core.config import Settings, get_settings
from app.core.exceptions import PermissionDeniedError
from app.db.models import (
    MCPCapabilitySnapshot,
    MCPServer,
)
from app.mcp.connection import MCPConnectionContext, MCPConnectionError, MCPConnectionManager
from app.mcp.discovery import (
    persist_prompts,
    persist_resources,
    persist_tools,
    snapshot_fingerprint,
)
from app.mcp.registry import _session_factory
from app.mcp.schemas import MCPConnectionTestResult


def _now() -> datetime:
    return datetime.now(UTC)


class MCPGateway:
    """Discovery gateway; execution is added through the existing ToolRegistry."""

    def __init__(
        self,
        manager: MCPConnectionManager | None = None,
        database_url: str | None = None,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        self.manager = manager or MCPConnectionManager(
            database_url=database_url, settings=self.settings
        )
        self.session_factory = _session_factory(database_url, settings=self.settings)

    @staticmethod
    async def _list_all(session, method_name: str) -> list[Any]:
        """Read every MCP pagination page without trusting remote page sizes."""

        values: list[Any] = []
        cursor: str | None = None
        while True:
            page = await getattr(session, method_name)(cursor)
            values.extend(getattr(page, method_name.removeprefix("list_") or "items", []))
            cursor = getattr(page, "nextCursor", None)
            if not cursor:
                return values

    async def test_connection(
        self, server: MCPServer, *, direct_stdio_worker: bool = False
    ) -> MCPConnectionTestResult:
        started = time.perf_counter()
        try:
            async with self.manager.open(
                server,
                context=MCPConnectionContext(direct_stdio_worker=direct_stdio_worker),
            ) as (_, initialize):
                return MCPConnectionTestResult(
                    status="healthy",
                    reachable=True,
                    protocol_version=initialize.get("protocolVersion"),
                    server_info=initialize.get("serverInfo") or {},
                    capabilities=initialize.get("capabilities") or {},
                    latency_ms=round((time.perf_counter() - started) * 1000),
                )
        except MCPConnectionError as exc:
            return MCPConnectionTestResult(
                status="failed",
                reachable=False,
                latency_ms=round((time.perf_counter() - started) * 1000),
                error_code=exc.code,
                error_message=exc.message,
            )

    async def sync_server(
        self, server: MCPServer, *, direct_stdio_worker: bool = False
    ) -> dict[str, Any]:
        if not server.enabled and server.status not in {"draft", "unknown"}:
            raise PermissionDeniedError("MCP server must be enabled before discovery")
        try:
            async with self.manager.open(
                server,
                context=MCPConnectionContext(direct_stdio_worker=direct_stdio_worker),
            ) as (session, initialize):
                tools = (
                    await self._list_all(session, "list_tools")
                    if initialize.get("capabilities", {}).get("tools") is not None
                    else None
                )
                resources = (
                    await self._list_all(session, "list_resources")
                    if initialize.get("capabilities", {}).get("resources") is not None
                    else None
                )
                prompts = (
                    await self._list_all(session, "list_prompts")
                    if initialize.get("capabilities", {}).get("prompts") is not None
                    else None
                )
        except MCPConnectionError:
            raise
        except Exception as exc:
            raise MCPConnectionError("MCP_SERVER_UNREACHABLE", "MCP discovery failed") from exc

        payload = {
            "tools": [item.model_dump(mode="json", by_alias=True) for item in (tools or [])],
            "resources": [
                item.model_dump(mode="json", by_alias=True)
                for item in (resources or [])
            ],
            "prompts": [
                item.model_dump(mode="json", by_alias=True)
                for item in (prompts or [])
            ],
        }
        with self.session_factory() as db:
            snapshot = MCPCapabilitySnapshot(
                id=f"mcp_snapshot_{uuid4().hex[:24]}",
                server_id=server.id,
                protocol_version=str(initialize.get("protocolVersion") or ""),
                server_info_json=initialize.get("serverInfo") or {},
                server_capabilities_json=initialize.get("capabilities") or {},
                instructions=initialize.get("instructions"),
                tool_count=len(payload["tools"]),
                resource_count=len(payload["resources"]),
                prompt_count=len(payload["prompts"]),
                fingerprint=snapshot_fingerprint(payload),
                created_at=_now(),
            )
            db.add(snapshot)
            persist_tools(db, server, payload["tools"])
            persist_resources(db, server, payload["resources"])
            persist_prompts(db, server, payload["prompts"])
            server.status = "healthy"
            server.updated_at = _now()
            db.merge(server)
            db.commit()
        return {
            "server_id": server.id,
            "snapshot_id": snapshot.id,
            "status": "healthy",
            "protocol_version": snapshot.protocol_version,
            "tool_count": snapshot.tool_count,
            "resource_count": snapshot.resource_count,
            "prompt_count": snapshot.prompt_count,
            "fingerprint": snapshot.fingerprint,
        }
