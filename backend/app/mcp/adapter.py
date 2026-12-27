from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.db.models import MCPServer
from app.mcp.execution import MCPExecutionService
from app.mcp.registry import _session_factory
from app.platform.jobs.celery_app import celery_app
from app.tools.schemas import ToolContext


def _is_stdio(server_id: str | None) -> bool:
    if not server_id:
        return False
    with _session_factory()() as db:
        server = db.scalar(select(MCPServer).where(MCPServer.id == server_id))
        return bool(server and server.transport == "stdio")


async def mcp_tool_adapter_handler(params: dict, context: ToolContext) -> dict:
    tool_name = context.metadata.get("tool_name", "")
    server_id = context.metadata.get("server_id")
    if _is_stdio(server_id):
        service = MCPExecutionService()
        prepared_context = context.model_copy(deep=True)
        prepared_context.metadata["mcp_prepare_only"] = True
        prepared = await service.execute_registry_tool(tool_name, params, prepared_context)
        if prepared.get("status") != "queued":
            return prepared
        context.metadata["mcp_execution_id"] = prepared["execution_id"]
        context.metadata.pop("mcp_prepare_only", None)
        result = celery_app.send_task(
            "qcopilot.mcp.local.execute",
            args=[tool_name, params, context.model_dump(mode="json")],
            queue="mcp.local",
        )
        return await asyncio.to_thread(result.get, timeout=120)
    return await MCPExecutionService().execute_registry_tool(tool_name, params, context)
