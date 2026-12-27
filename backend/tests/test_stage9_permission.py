from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Mission, MissionRun, Project
from app.mission.permission import (
    ConfirmationSecurityError,
    MissionConfirmationService,
    PermissionPropagator,
    PermissionSnapshot,
    ToolConfirmationSnapshot,
)
from app.tools.schemas import ToolDefinition


def test_permission_is_an_intersection_and_rechecks_current_scope() -> None:
    snapshot = PermissionSnapshot(
        user_id="user_001",
        organization_id="org_001",
        project_id="project_001",
        allowed_tool_ids=["data.query", "report.plan"],
    )
    mission_policy = {"allowed_tool_ids": ["data.query"]}
    agent_policy = {"allowed_tool_ids": ["data.query", "data.layer.search"]}
    assert PermissionPropagator().allows(
        snapshot, mission_policy, agent_policy, "data.query"
    )
    assert not PermissionPropagator().allows(
        snapshot, mission_policy, agent_policy, "report.plan"
    )
    with pytest.raises(PermissionError):
        PermissionPropagator().require_current(
            snapshot,
            PermissionSnapshot(
                user_id="user_001",
                organization_id="org_001",
                project_id="project_002",
                allowed_tool_ids=["data.query"],
            ),
            "data.query",
        )


def test_high_risk_tool_requires_exact_frozen_confirmation_snapshot() -> None:
    tool = ToolDefinition(
        name="mcp.write",
        display_name="write",
        description="write",
        category="mcp",
        risk_level="high",
        requires_confirmation=True,
        side_effect="write",
        idempotent=False,
    )
    snapshot = ToolConfirmationSnapshot(
        tool_id="mcp.write",
        schema_fingerprint="schema_a",
        sanitized_params={"record_id": "r1"},
        risk_level="high",
        side_effect="write",
    )
    service = PermissionPropagator()
    assert service.tool_confirmation_satisfied(tool, snapshot, snapshot)
    assert not service.tool_confirmation_satisfied(
        tool,
        snapshot.model_copy(update={"sanitized_params": {"record_id": "r2"}}),
        snapshot,
    )


def test_mission_confirmation_requires_authenticated_user_action(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'confirmation.db'}"
    Base.metadata.create_all(create_engine(url))
    service = MissionConfirmationService(url)
    now = datetime.now(UTC)
    with service.session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Confirmation Test",
                description="",
                status="active",
                updated_at=now,
                metadata_json={},
            )
        )
        session.add(
            Mission(
                id="mission_confirmation",
                project_id="project_001",
                title="Confirmation",
                goal="Confirmation",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            MissionRun(
                id="run_confirmation",
                mission_id="mission_confirmation",
                status="waiting_user",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    item = service.request("run_confirmation", "branch", {"branch": "write"})
    with pytest.raises(ConfirmationSecurityError):
        service.resolve(item.id, approved=True, authenticated_user_id=None)
    resolved = service.resolve(item.id, approved=True, authenticated_user_id="user_001")
    assert resolved.status == "approved"
