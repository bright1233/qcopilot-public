from __future__ import annotations

import asyncio
import socket
from typing import Any

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.models import MCPServer
from app.mcp.execution import MCPExecutionService
from app.mcp.gateway import MCPGateway
from app.mcp.registry import _session_factory
from app.platform.jobs.celery_app import celery_app
from app.tools.schemas import ToolContext


def _server(server_id: str, settings: Settings | None = None) -> MCPServer:
    with _session_factory(settings=settings)() as db:
        item = db.scalar(select(MCPServer).where(MCPServer.id == server_id))
        if item is None:
            raise KeyError(f"MCP server not found: {server_id}")
        db.expunge(item)
        return item


@celery_app.task(name="qcopilot.mcp.local.health")
def local_health_task() -> dict[str, Any]:
    runtime_settings = get_settings()
    return {
        "worker_name": socket.gethostname(),
        "queue": runtime_settings.celery_mcp_queue,
        "runtime": "mcp.local",
        "stdio_enabled": runtime_settings.mcp_stdio_enabled,
    }


@celery_app.task(name="qcopilot.mcp.local.test")
def local_test_task(server_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        runtime_settings = get_settings()
        server = _server(server_id, runtime_settings)
        result = await MCPGateway(settings=runtime_settings).test_connection(
            server, direct_stdio_worker=True
        )
        return result.model_dump(mode="json")

    return asyncio.run(run())


@celery_app.task(name="qcopilot.mcp.local.sync")
def local_sync_task(server_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        runtime_settings = get_settings()
        server = _server(server_id, runtime_settings)
        return await MCPGateway(settings=runtime_settings).sync_server(
            server, direct_stdio_worker=True
        )

    return asyncio.run(run())


@celery_app.task(name="qcopilot.mcp.local.execute", bind=True, acks_late=True)
def local_execute_task(
    task: Any,
    tool_registry_id: str,
    params: dict[str, Any],
    context_json: dict[str, Any],
) -> dict[str, Any]:
    del task

    async def run() -> dict[str, Any]:
        runtime_settings = get_settings()
        context = ToolContext.model_validate(context_json)
        context.metadata["mcp_direct_stdio_worker"] = True
        return await MCPExecutionService(settings=runtime_settings).execute_registry_tool(
            tool_registry_id, params, context
        )

    return asyncio.run(run())
