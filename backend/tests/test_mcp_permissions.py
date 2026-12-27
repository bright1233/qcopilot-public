from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from starlette.requests import Request

from app.api.v1 import mcp as mcp_api
from app.core.exceptions import PermissionDeniedError
from app.db.base import Base
from app.db.models import MCPPermission, MCPServer, MCPTool, MCPToolBinding
from app.mcp.permissions import MCPPermissionService
from app.mcp.resource import MCPResourceService
from app.mcp.schemas import MCPPermissionPatch
from app.tools.schemas import ToolContext


def _request(user: dict) -> Request:
    request = Request(
        {"type": "http", "method": "GET", "path": "/mcp/servers", "headers": []}
    )
    request.state.current_user = user
    return request


def _seed_permission_database(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'mcp-permissions.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    from sqlalchemy.orm import Session

    now = datetime.now(UTC)
    with Session(engine) as db:
        db.add(
            MCPServer(
                id="server_1",
                server_key="readonly_server",
                name="Readonly MCP",
                description="",
                transport="streamable_http",
                endpoint="http://127.0.0.1:9100/mcp",
                address="http://127.0.0.1:9100/mcp",
                scope_type="project",
                project_id="project_a",
                status="healthy",
                enabled=True,
                created_by="user_admin",
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            MCPTool(
                id="tool_1",
                server_id="server_1",
                remote_name="list_layers",
                display_name="List layers",
                description="Read layers",
                schema_fingerprint="sha256:tool-v1",
                enabled=True,
                review_status="approved",
                risk_level="low",
                side_effect="read",
                idempotent=True,
                requires_confirmation=False,
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            MCPToolBinding(
                id="binding_1",
                mcp_tool_id="tool_1",
                tool_registry_id="mcp.readonly_server.list_layers",
                enabled=True,
                risk_level="low",
                side_effect="read",
                idempotent=True,
                confirmation_policy="policy",
                schema_fingerprint="sha256:tool-v1",
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            MCPPermission(
                id="permission_1",
                server_id="server_1",
                mcp_tool_id="tool_1",
                subject_type="role",
                subject_id="analyst",
                scope_type="project",
                project_id="project_a",
                actions_json=["read"],
                enabled=True,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()
    return database_url


def test_mcp_permission_update_is_persistent_and_audited(tmp_path) -> None:
    database_url = _seed_permission_database(tmp_path)
    service = MCPPermissionService(database_url)

    items = service.list(user_id="user_admin", project_id="project_a")
    assert len(items) == 1
    assert items[0].schema_fingerprint == "sha256:tool-v1"

    updated = service.update(
        "permission_1",
        MCPPermissionPatch(enabled=False, actions=["read", "execute", "read"]),
        user_id="user_platform_admin",
        permissions=["mcp.manage"],
        project_id="project_a",
    )
    assert updated.enabled is False
    assert updated.actions == ["read", "execute"]

    refreshed = MCPPermissionService(database_url).list(
        user_id="user_platform_admin", project_id="project_a"
    )
    assert refreshed[0].enabled is False
    assert refreshed[0].actions == ["read", "execute"]


def test_mcp_permission_update_rejects_non_admin(tmp_path) -> None:
    database_url = _seed_permission_database(tmp_path)
    service = MCPPermissionService(database_url)

    try:
        service.update(
            "permission_1",
            MCPPermissionPatch(enabled=False),
            user_id="user_analyst",
            permissions=["mcp.tool.execute"],
            project_id="project_a",
        )
    except Exception as exc:
        assert "management permission" in str(exc)
    else:
        raise AssertionError("non-admin permission update unexpectedly succeeded")


def test_mcp_resource_list_requires_permission_and_accepts_admin_wildcard(tmp_path) -> None:
    database_url = _seed_permission_database(tmp_path)
    service = MCPResourceService(database_url=database_url)

    with pytest.raises(PermissionDeniedError):
        service.list(
            "server_1",
            ToolContext(user_id="user_a", project_id="project_a", task_id="task_resource_1"),
        )

    assert service.list(
        "server_1",
        ToolContext(
            user_id="user_platform_admin",
            project_id="project_a",
            task_id="task_resource_2",
            permissions=["*"],
        ),
    ) == []


@pytest.mark.asyncio
async def test_mcp_server_list_query_project_requires_membership(monkeypatch) -> None:
    class FakeRegistry:
        def list(self, **_kwargs):
            raise AssertionError("unauthorized project must be rejected before listing")

    monkeypatch.setattr(mcp_api, "get_mcp_registry", lambda: FakeRegistry())
    monkeypatch.setattr(mcp_api, "has_project_read_access", lambda _user, _project: False)

    with pytest.raises(PermissionDeniedError):
        await mcp_api.list_servers(
            _request({"id": "user-1", "permissions": ["mcp.resource.read"]}),
            project_id="project-private",
        )


@pytest.mark.asyncio
async def test_mcp_server_create_rejects_unrelated_payload_project(monkeypatch) -> None:
    monkeypatch.setattr(mcp_api, "has_project_access", lambda _user, _project: False)
    with pytest.raises(PermissionDeniedError):
        await mcp_api.create_server(
            _request({"id": "user-editor", "permissions": ["mcp.resource.read"]}),
            mcp_api.MCPServerCreate(
                server_key="project_server",
                name="Project server",
                endpoint="https://example.com/mcp",
                scope_type="project",
                project_id="project-private",
            ),
        )


@pytest.mark.asyncio
async def test_mcp_permission_list_query_project_requires_membership(monkeypatch) -> None:
    class FakePermissionService:
        def list(self, **_kwargs):
            raise AssertionError("unauthorized project must be rejected before listing")

    monkeypatch.setattr(mcp_api, "MCPPermissionService", lambda: FakePermissionService())
    monkeypatch.setattr(mcp_api, "has_project_read_access", lambda _user, _project: False)

    with pytest.raises(PermissionDeniedError):
        await mcp_api.list_permissions(
            _request({"id": "user-1", "permissions": ["mcp.resource.read"]}),
            project_id="project-private",
        )


@pytest.mark.asyncio
async def test_mcp_workflow_tools_query_project_requires_membership(monkeypatch) -> None:
    class FakeReviewService:
        def list_workflow_compatible(self, **_kwargs):
            raise AssertionError("unauthorized project must be rejected before listing")

    monkeypatch.setattr(mcp_api, "MCPToolReviewService", lambda: FakeReviewService())
    monkeypatch.setattr(mcp_api, "has_project_read_access", lambda _user, _project: False)

    with pytest.raises(PermissionDeniedError):
        await mcp_api.list_workflow_compatible_tools(
            _request({"id": "user-1", "permissions": ["mcp.resource.read"]}),
            project_id="project-private",
        )
