from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.core.exceptions import PermissionDeniedError
from app.db import models  # noqa: F401
from app.db.base import Base
from app.mcp.credential_metadata import CredentialMetadataService
from app.mcp.execution import MCPExecutionError, MCPExecutionService
from app.mcp.mapping import MCPToolDefinitionMapper, registry_tool_id
from app.mcp.registry import MCPServerRegistry
from app.mcp.review import MCPToolReviewService
from app.mcp.schemas import MCPServerCreate, MCPServerPatch, MCPToolPolicyPatch
from app.mcp.security import (
    EgressPolicy,
    MCPSSRFBlocked,
    redact,
    schema_fingerprint,
    validate_http_endpoint_shape,
)


def _registry() -> MCPServerRegistry:
    registry = MCPServerRegistry("sqlite+pysqlite:///:memory:")
    engine = registry.session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    return registry


def test_server_creation_is_draft_and_not_enabled() -> None:
    registry = _registry()
    server = registry.create(
        MCPServerCreate(
            server_key="readonly_test",
            name="Readonly Test",
            endpoint="https://example.com/mcp",
        ),
        created_by="user_admin",
        permissions=["*"],
    )
    assert server.status == "draft"
    assert server.enabled is False
    assert server.credential_ref is None


def test_system_server_creation_requires_mcp_management_permission() -> None:
    registry = _registry()
    with pytest.raises(PermissionDeniedError):
        registry.create(
            MCPServerCreate(
                server_key="system_server",
                name="System server",
                endpoint="https://example.com/mcp",
            ),
            created_by="user_editor",
        )


def test_organization_server_creation_requires_matching_context() -> None:
    registry = _registry()
    with pytest.raises(PermissionDeniedError):
        registry.create(
            MCPServerCreate(
                server_key="organization_server",
                name="Organization server",
                endpoint="https://example.com/mcp",
                scope_type="organization",
                organization_id="org_a",
            ),
            created_by="org-admin",
            permissions=["mcp.manage"],
        )
    server = registry.create(
        MCPServerCreate(
            server_key="organization_server_ok",
            name="Organization server",
            endpoint="https://example.com/mcp",
            scope_type="organization",
            organization_id="org_a",
        ),
        created_by="org-admin",
        permissions=["mcp.manage"],
        organization_id="org_a",
    )
    assert server.organization_id == "org_a"


def test_project_scope_isolated_from_other_project() -> None:
    registry = _registry()
    server = registry.create(
        MCPServerCreate(
            server_key="project_server",
            name="Project Server",
            endpoint="https://example.com/mcp",
            scope_type="project",
            project_id="project_a",
        ),
        created_by="user_a",
        project_id="project_a",
    )
    assert registry.get(server.id, user_id="user_a", project_id="project_a").id == server.id
    with pytest.raises(PermissionDeniedError):
        registry.get(server.id, user_id="user_b", project_id="project_b")
    with pytest.raises(PermissionDeniedError):
        registry.get(server.id, user_id="user_admin", project_id="project_b")
    assert (
        registry.get(
            server.id,
            user_id="platform-admin-42",
            permissions=["*"],
            project_id="project_b",
        ).id
        == server.id
    )


def test_connection_change_forces_disabled_and_retest() -> None:
    registry = _registry()
    server = registry.create(
        MCPServerCreate(
            server_key="mutable_server",
            name="Mutable",
            endpoint="https://example.com/mcp",
        ),
        created_by="user_admin",
        permissions=["*"],
    )
    registry.patch(
        server.id,
        MCPServerPatch(enabled=True),
        user_id="user_platform_admin",
        permissions=["mcp.manage"],
    )
    changed = registry.patch(
        server.id,
        MCPServerPatch(endpoint="https://example.org/mcp"),
        user_id="user_platform_admin",
        permissions=["mcp.manage"],
    )
    assert changed.enabled is False
    assert changed.status == "unknown"


def test_fingerprint_changes_with_schema_and_redaction_never_keeps_secret() -> None:
    first = schema_fingerprint("lookup", {"type": "object"}, {"type": "object"})
    second = schema_fingerprint("lookup", {"type": "object", "required": ["id"]})
    assert first != second
    assert redact({"token": "secret", "nested": [{"password": "pw"}]}) == {
        "token": "***REDACTED***",
        "nested": [{"password": "***REDACTED***"}],
    }


def test_ssrf_shape_rejects_userinfo_and_non_http() -> None:
    with pytest.raises(MCPSSRFBlocked):
        validate_http_endpoint_shape("file:///etc/passwd")
    with pytest.raises(MCPSSRFBlocked):
        validate_http_endpoint_shape("https://user:secret@example.com/mcp")
    assert validate_http_endpoint_shape("https://example.com/mcp") == ("example.com", 443)
    assert validate_http_endpoint_shape("http://127.0.0.1:8765/mcp") == (
        "127.0.0.1",
        8765,
    )


def test_egress_policy_blocks_private_resolution_by_default() -> None:
    with pytest.raises(MCPSSRFBlocked):
        EgressPolicy().validate_resolved_addresses(["127.0.0.1"])
    policy = EgressPolicy(allow_private=True, allowed_networks=("10.0.0.0/8",))
    assert policy.validate_resolved_addresses(["10.0.0.1"]) == ["10.0.0.1"]


def test_credential_metadata_is_scoped_and_contains_no_secret_value() -> None:
    service = CredentialMetadataService("sqlite+pysqlite:///:memory:")
    engine = service.session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    item = service.bind(
        server_id="server_a",
        credential_ref="readonly_bearer",
        credential_owner="user_a",
        credential_type="bearer",
        project_id="project_a",
        metadata={"header": "Authorization"},
    )
    assert item.credential_ref == "readonly_bearer"
    assert "secret" not in item.metadata_json
    assert service.resolve(
        "readonly_bearer", server_id="server_a", user_id="user_a", project_id="project_a"
    ).id == item.id
    with pytest.raises(PermissionDeniedError):
        service.resolve(
            "readonly_bearer", server_id="server_a", user_id="user_b", project_id="project_b"
        )


def test_new_discovered_tool_is_pending_and_approval_creates_binding(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'mcp-review.db'}"
    registry = MCPServerRegistry(database_url)
    Base.metadata.create_all(registry.session_factory.kw["bind"])
    server = registry.create(
        MCPServerCreate(
            server_key="review_server",
            name="Review Server",
            endpoint="https://example.com/mcp",
        ),
        created_by="user_admin",
        permissions=["*"],
    )
    from app.db.models import MCPTool

    now = datetime.now(UTC)
    tool = MCPTool(
        id="mcp_tool_review_1",
        server_id=server.id,
        remote_name="delete_record",
        display_name="Delete record",
        description="Remote metadata is not a policy.",
        input_schema_json={"type": "object"},
        output_schema_json={},
        remote_annotations_json={"readOnlyHint": True},
        schema_fingerprint="fingerprint-v1",
        review_status="pending_review",
        created_at=now,
        updated_at=now,
    )
    with registry.session_factory() as db:
        db.add(tool)
        db.commit()
    mapped = MCPToolDefinitionMapper().map(server, tool)
    assert mapped.enabled is False
    assert mapped.name == registry_tool_id(server, tool)
    approved = MCPToolReviewService(database_url).approve(
        tool.id,
        MCPToolPolicyPatch(
            risk_level="high",
            side_effect="write",
            idempotent=False,
            requires_confirmation=True,
        ),
        user_id="user_platform_admin",
        permissions=["mcp.manage"],
    )
    assert approved.review_status == "approved"
    assert approved.enabled is True


def test_execution_requires_permission_and_freezes_confirmation_params(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'mcp-execution.db'}"
    registry = MCPServerRegistry(database_url)
    Base.metadata.create_all(registry.session_factory.kw["bind"])
    server = registry.create(
        MCPServerCreate(
            server_key="execution_server",
            name="Execution Server",
            endpoint="https://example.com/mcp",
        ),
        created_by="user_admin",
        permissions=["*"],
    )
    from app.db.models import MCPTool, MCPToolBinding

    now = datetime.now(UTC)
    server.enabled = True
    server.status = "healthy"
    tool = MCPTool(
        id="mcp_tool_execution_1",
        server_id=server.id,
        remote_name="update_record",
        display_name="Update record",
        input_schema_json={"type": "object", "required": ["id"]},
        output_schema_json={},
        remote_annotations_json={"readOnlyHint": True},
        schema_fingerprint="execution-fingerprint",
        review_status="approved",
        enabled=True,
        risk_level="high",
        side_effect="write",
        idempotent=False,
        requires_confirmation=True,
        created_at=now,
        updated_at=now,
    )
    binding = MCPToolBinding(
        id="mcp_binding_execution_1",
        mcp_tool_id=tool.id,
        tool_registry_id="mcp.execution_server.update_record",
        enabled=True,
        risk_level="high",
        side_effect="write",
        idempotent=False,
        confirmation_policy="mandatory",
        schema_fingerprint=tool.schema_fingerprint,
        created_at=now,
        updated_at=now,
    )
    with registry.session_factory() as db:
        db.add_all([server, tool, binding])
        db.commit()
    service = MCPExecutionService(database_url=database_url)
    from app.tools.schemas import ToolContext

    context = ToolContext(
        user_id="user_admin",
        project_id="project_a",
        task_id="task_mcp_1",
        permissions=["mcp.tool.execute"],
        metadata={"confirmed": False},
    )
    waiting = asyncio.run(
        service.execute_registry_tool(
            "mcp.execution_server.update_record", {"id": "record-1", "token": "secret"}, context
        )
    )
    assert waiting["status"] == "waiting_user"
    assert waiting["confirmation"]["sanitized_params"]["token"] == "***REDACTED***"
    admin_context = ToolContext(
        user_id="user_admin",
        project_id="project_a",
        task_id="task_mcp_admin",
        permissions=["*"],
        metadata={"confirmed": False},
    )
    admin_waiting = asyncio.run(
        service.execute_registry_tool(
            "mcp.execution_server.update_record", {"id": "record-2"}, admin_context
        )
    )
    assert admin_waiting["status"] == "waiting_user"
    denied = ToolContext(user_id="user_admin", project_id="project_a", task_id="task_mcp_2")
    with pytest.raises(MCPExecutionError, match="permission"):
        asyncio.run(
            service.execute_registry_tool(
                "mcp.execution_server.update_record", {"id": "record-1"}, denied
            )
        )


def test_execution_rechecks_project_scope_at_service_boundary(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'mcp-project-scope.db'}"
    registry = MCPServerRegistry(database_url)
    Base.metadata.create_all(registry.session_factory.kw["bind"])
    server = registry.create(
        MCPServerCreate(
            server_key="project_execution_server",
            name="Project Execution Server",
            endpoint="https://example.com/mcp",
            scope_type="project",
            project_id="project_a",
        ),
        created_by="user_a",
        project_id="project_a",
    )
    from app.db.models import MCPTool, MCPToolBinding

    now = datetime.now(UTC)
    server.enabled = True
    server.status = "healthy"
    tool = MCPTool(
        id="mcp_tool_project_scope_1",
        server_id=server.id,
        remote_name="read_record",
        display_name="Read record",
        input_schema_json={"type": "object"},
        output_schema_json={},
        schema_fingerprint="project-scope-fingerprint",
        review_status="approved",
        enabled=True,
        risk_level="low",
        side_effect="read",
        idempotent=True,
        created_at=now,
        updated_at=now,
    )
    binding = MCPToolBinding(
        id="mcp_binding_project_scope_1",
        mcp_tool_id=tool.id,
        tool_registry_id="mcp.project_execution_server.read_record",
        enabled=True,
        risk_level="low",
        side_effect="read",
        idempotent=True,
        confirmation_policy="policy",
        schema_fingerprint=tool.schema_fingerprint,
        created_at=now,
        updated_at=now,
    )
    with registry.session_factory() as db:
        db.add_all([server, tool, binding])
        db.commit()

    service = MCPExecutionService(database_url=database_url)
    from app.tools.schemas import ToolContext

    context = ToolContext(
        user_id="user_b",
        project_id="project_b",
        task_id="task_mcp_project_scope",
        permissions=["mcp.tool.execute"],
    )
    with pytest.raises(MCPExecutionError, match="scope"):
        asyncio.run(
            service.execute_registry_tool(
                "mcp.project_execution_server.read_record", {}, context
            )
        )


def test_management_cancel_keeps_project_scope(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'mcp-cancel-scope.db'}"
    service = MCPExecutionService(database_url=database_url)
    engine = service.session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    execution = models.MCPExecution(
        id="mcp_execution_scope_1",
        user_id="owner_a",
        organization_id="org_a",
        project_id="project_a",
        server_id="server_a",
        mcp_tool_id="tool_a",
        tool_registry_id="mcp.server_a.tool_a",
        schema_fingerprint="scope-fingerprint",
        status="pending",
        created_at=now,
        updated_at=now,
    )
    with service.session_factory() as db:
        db.add(execution)
        db.commit()

    with pytest.raises(PermissionDeniedError, match="project scope"):
        service.cancel(
            execution.id,
            actor_id="manager_a",
            permissions=["mcp.manage"],
            organization_id="org_a",
            project_id="project_b",
        )
    result = service.cancel(
        execution.id,
        actor_id="manager_a",
        permissions=["mcp.manage"],
        organization_id="org_a",
        project_id="project_a",
    )
    assert result["status"] == "cancelled"
