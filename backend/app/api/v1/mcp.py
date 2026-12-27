from __future__ import annotations

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.core.exceptions import AppError, PermissionDeniedError
from app.core.response import ApiEnvelope, PageData, success
from app.core.security import has_project_access, has_project_read_access
from app.db.models import MCPEvent, MCPServer, MCPTool
from app.mcp.permissions import MCPPermissionService
from app.mcp.registry import _session_factory, get_mcp_registry
from app.mcp.review import MCPToolReviewService
from app.mcp.schemas import (
    MCPPermissionPatch,
    MCPServerCreate,
    MCPServerPatch,
    MCPServerRead,
    MCPToolPolicyPatch,
)
from app.tools.schemas import ToolContext

router = APIRouter()


def _actor(
    request: Request,
    *,
    writable: bool = False,
    requested_project_id: str | None = None,
) -> tuple[str, str | None, str | None]:
    user = getattr(request.state, "current_user", None) or {
        "id": "user_admin",
        "permissions": ["*"],
    }
    header_project_id = request.headers.get("X-Project-Id")
    if (
        requested_project_id
        and header_project_id
        and requested_project_id != header_project_id
    ):
        raise PermissionDeniedError(detail={"project_id": requested_project_id})
    project_id = requested_project_id or header_project_id
    allowed = has_project_access if writable else has_project_read_access
    if project_id and not allowed(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    return (
        str(user["id"]),
        request.headers.get("X-Organization-Id"),
        project_id,
    )


def _permissions(request: Request, user_id: str) -> list[str]:
    del user_id
    user = getattr(request.state, "current_user", None) or {
        "permissions": ["*"],
    }
    values = list(user.get("permissions", []))
    if "*" in values:
        values.extend(["mcp.tool.execute", "mcp.resource.read"])
    return values


def _read(item) -> MCPServerRead:
    return MCPServerRead.model_validate(item, from_attributes=True)


@router.get(
    "/servers", response_model=ApiEnvelope[PageData[MCPServerRead]], summary="List MCP servers"
)
async def list_servers(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = None,
):
    user_id, organization_id, project_id = _actor(
        request, requested_project_id=project_id
    )
    items = get_mcp_registry().list(
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    start = (page - 1) * page_size
    data = PageData[MCPServerRead](
        items=[_read(item) for item in items[start : start + page_size]],
        total=len(items),
        page=page,
        page_size=page_size,
    )
    return success(request, data)


@router.post(
    "/servers",
    response_model=ApiEnvelope[MCPServerRead],
    summary="Register MCP server draft",
)
async def create_server(request: Request, payload: MCPServerCreate):
    user_id, organization_id, project_id = _actor(
        request,
        writable=True,
        requested_project_id=payload.project_id,
    )
    if (
        payload.organization_id
        and organization_id
        and payload.organization_id != organization_id
    ):
        raise PermissionDeniedError(detail={"organization_id": payload.organization_id})
    if payload.project_id and project_id != payload.project_id:
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    item = get_mcp_registry().create(
        payload,
        created_by=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, _read(item), message="MCP server draft created")


@router.get(
    "/servers/{server_id}", response_model=ApiEnvelope[MCPServerRead], summary="Get MCP server"
)
async def get_server(server_id: str, request: Request):
    user_id, organization_id, project_id = _actor(request)
    item = get_mcp_registry().get(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, _read(item))


@router.patch(
    "/servers/{server_id}", response_model=ApiEnvelope[MCPServerRead], summary="Update MCP server"
)
async def patch_server(server_id: str, request: Request, payload: MCPServerPatch):
    user_id, organization_id, project_id = _actor(request, writable=True)
    item = get_mcp_registry().patch(
        server_id,
        payload,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, _read(item))


@router.delete(
    "/servers/{server_id}",
    response_model=ApiEnvelope[MCPServerRead],
    summary="Disable MCP server",
)
async def disable_server(server_id: str, request: Request):
    user_id, organization_id, project_id = _actor(request, writable=True)
    item = get_mcp_registry().disable(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, _read(item), message="MCP server disabled")


@router.get("/servers/{server_id}/tools", summary="List discovered MCP tools")
async def list_server_tools(server_id: str, request: Request):
    from app.mcp.discovery import list_persisted_tools

    user_id, organization_id, project_id = _actor(request)
    get_mcp_registry().get(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, {"items": list_persisted_tools(server_id)})


@router.get("/tools", summary="List all discovered MCP tools")
async def list_tools(request: Request, server_id: str | None = None):
    user_id, organization_id, project_id = _actor(request)
    factory = _session_factory()
    with factory() as db:
        query = select(MCPServer, MCPTool).join(MCPTool, MCPTool.server_id == MCPServer.id)
        if server_id:
            query = query.where(MCPServer.id == server_id)
        rows = db.execute(query).all()
        items = []
        for server, tool in rows:
            from app.mcp.registry import _scope_visible

            if not _scope_visible(
                server,
                user_id=user_id,
                permissions=_permissions(request, user_id),
                organization_id=organization_id,
                project_id=project_id,
            ):
                continue
            items.append(
                {
                    "id": tool.id,
                    "server_id": server.id,
                    "server_name": server.name,
                    "remote_name": tool.remote_name,
                    "display_name": tool.display_name,
                    "description": tool.description,
                    "input_schema": tool.input_schema_json,
                    "output_schema": tool.output_schema_json,
                    "schema_fingerprint": tool.schema_fingerprint,
                    "review_status": tool.review_status,
                    "enabled": tool.enabled,
                    "risk_level": tool.risk_level,
                    "side_effect": tool.side_effect,
                    "idempotent": tool.idempotent,
                    "requires_confirmation": tool.requires_confirmation,
                    "workflow_compatible": tool.workflow_compatible,
                }
            )
    return success(request, {"items": items})


@router.get("/audit", summary="List MCP audit events")
async def list_audit(
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    project_id: str | None = Query(default=None, min_length=1, max_length=64),
):
    requested_project_id = project_id
    user_id, organization_id, header_project_id = _actor(request)
    if requested_project_id and header_project_id and requested_project_id != header_project_id:
        raise PermissionDeniedError(detail={"project_id": requested_project_id})
    project_id = requested_project_id or header_project_id
    user = getattr(request.state, "current_user", None)
    if project_id and user and not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    factory = _session_factory()
    with factory() as db:
        rows = db.execute(
            select(MCPEvent, MCPServer)
            .outerjoin(MCPServer, MCPServer.id == MCPEvent.server_id)
            .where(MCPEvent.execution_id.is_(None))
            .order_by(MCPEvent.created_at.desc())
            .limit(limit)
        ).all()
        from app.mcp.registry import _scope_visible

        items = [
            {
                "id": event.id,
                "event_type": event.event_type,
                "server_id": event.server_id,
                "server_name": server.name if server else None,
                "tool_id": event.mcp_tool_id,
                "task_id": event.task_id,
                "data": event.data_json,
                "created_at": event.created_at,
            }
            for event, server in rows
            if server is None
            or _scope_visible(
                server,
                user_id=user_id,
                permissions=_permissions(request, user_id),
                organization_id=organization_id,
                project_id=project_id,
            )
        ]
    return success(request, {"items": items})


@router.get("/permissions", summary="List persisted MCP permissions")
async def list_permissions(request: Request, project_id: str | None = None):
    user_id, organization_id, resolved_project_id = _actor(
        request, requested_project_id=project_id
    )
    items = MCPPermissionService().list(
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=resolved_project_id,
    )
    return success(request, {"items": [item.model_dump(mode="json") for item in items]})


@router.patch("/permissions/{permission_id}", summary="Update persisted MCP permission")
async def patch_permission(permission_id: str, payload: MCPPermissionPatch, request: Request):
    user_id, organization_id, project_id = _actor(request, writable=True)
    item = MCPPermissionService().update(
        permission_id,
        payload,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, item.model_dump(mode="json"), message="MCP permission updated")


@router.post("/executions/{execution_id}/cancel", summary="Cancel MCP execution")
async def cancel_execution(execution_id: str, request: Request):
    from app.mcp.execution import MCPExecutionService

    user_id, organization_id, project_id = _actor(request)
    result = MCPExecutionService().cancel(
        execution_id,
        actor_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, result, message="MCP cancellation requested")


@router.get("/tools/workflow-compatible", summary="List MCP tools approved for Workflow")
async def list_workflow_compatible_tools(request: Request, project_id: str | None = None):
    user_id, organization_id, resolved_project_id = _actor(
        request, requested_project_id=project_id
    )
    items = MCPToolReviewService().list_workflow_compatible(
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=resolved_project_id,
    )
    return success(request, {"items": [item.model_dump() for item in items]})


@router.get("/servers/{server_id}/resources", summary="List discovered MCP resources")
async def list_server_resources(server_id: str, request: Request):
    from app.mcp.resource import MCPResourceService

    user_id, organization_id, project_id = _actor(request)
    get_mcp_registry().get(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(
        request,
        {
            "items": MCPResourceService().list(
                server_id,
                ToolContext(
                    user_id=user_id,
                    project_id=project_id,
                    task_id="mcp-resource-list",
                    permissions=_permissions(request, user_id),
                    metadata={"organization_id": organization_id},
                ),
            )
        },
    )


@router.post("/resources/{resource_id}/enable", summary="Approve MCP resource")
async def enable_resource(resource_id: str, request: Request):
    from app.mcp.resource import MCPResourceService

    user_id, organization_id, project_id = _actor(request, writable=True)
    item = MCPResourceService().set_enabled(
        resource_id,
        enabled=True,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, {"resource_id": item.id, "enabled": item.enabled})


@router.post("/resources/{resource_id}/disable", summary="Disable MCP resource")
async def disable_resource(resource_id: str, request: Request):
    from app.mcp.resource import MCPResourceService

    user_id, organization_id, project_id = _actor(request, writable=True)
    item = MCPResourceService().set_enabled(
        resource_id,
        enabled=False,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(request, {"resource_id": item.id, "enabled": item.enabled})


@router.post("/resources/{resource_id}/read", summary="Read an approved MCP resource")
async def read_resource(resource_id: str, request: Request):
    from app.mcp.resource import MCPResourceService

    user_id, organization_id, project_id = _actor(request)
    if not project_id:
        raise AppError(
            "MCP resource access requires project context",
            code=42200,
            detail={"code": "missing_project_context"},
            status_code=422,
        )
    result = await MCPResourceService().read(
        resource_id,
        ToolContext(
            user_id=user_id,
            project_id=project_id,
            task_id=request.headers.get("X-Task-Id", "mcp-resource-read"),
            permissions=_permissions(request, user_id),
            metadata={"organization_id": organization_id},
        ),
    )
    return success(request, result)


@router.post("/servers/{server_id}/test", summary="Test MCP server connection")
async def test_server(server_id: str, request: Request):
    from app.mcp.gateway import MCPGateway

    user_id, organization_id, project_id = _actor(request, writable=True)
    server = get_mcp_registry().get(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    result = await MCPGateway().test_connection(server)
    return success(request, result.model_dump(mode="json"))


@router.post("/servers/{server_id}/sync", summary="Discover MCP capabilities")
async def sync_server(server_id: str, request: Request):
    from app.mcp.gateway import MCPGateway

    user_id, organization_id, project_id = _actor(request, writable=True)
    server = get_mcp_registry().get(
        server_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    result = await MCPGateway().sync_server(server)
    return success(request, result)


@router.post("/tools/{tool_id}/approve", summary="Approve and enable MCP tool")
async def approve_tool(tool_id: str, request: Request, payload: MCPToolPolicyPatch):
    user_id, organization_id, project_id = _actor(request, writable=True)
    tool = MCPToolReviewService().approve(
        tool_id,
        payload,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(
        request,
        {"tool_id": tool.id, "review_status": tool.review_status, "enabled": tool.enabled},
    )


@router.post("/tools/{tool_id}/disable", summary="Disable MCP tool")
async def disable_tool(tool_id: str, request: Request):
    user_id, organization_id, project_id = _actor(request, writable=True)
    tool = MCPToolReviewService().disable(
        tool_id,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(
        request,
        {"tool_id": tool.id, "review_status": tool.review_status, "enabled": tool.enabled},
    )


@router.patch("/tools/{tool_id}/policy", summary="Update MCP tool policy")
async def patch_tool_policy(tool_id: str, request: Request, payload: MCPToolPolicyPatch):
    user_id, organization_id, project_id = _actor(request, writable=True)
    service = MCPToolReviewService()
    tool = service.approve(
        tool_id,
        payload,
        user_id=user_id,
        permissions=_permissions(request, user_id),
        organization_id=organization_id,
        project_id=project_id,
    )
    return success(
        request,
        {"tool_id": tool.id, "review_status": tool.review_status, "enabled": tool.enabled},
    )
