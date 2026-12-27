from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import MissionConfirmation
from app.tools.schemas import ToolDefinition


class ConfirmationSecurityError(PermissionError):
    """Raised when a Mission confirmation is not a real authenticated action."""


class PermissionSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    organization_id: str | None = None
    project_id: str
    role: str | None = None
    permissions: list[str] = Field(default_factory=list)
    allowed_tool_ids: list[str] = Field(default_factory=list)
    allowed_tool_tags: list[str] = Field(default_factory=list)
    permission_version: str | None = None
    generated_at: str | None = None


class ToolConfirmationSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    tool_id: str
    schema_fingerprint: str
    sanitized_params: dict[str, Any]
    risk_level: str
    side_effect: str


class MissionConfirmationRecord(BaseModel):
    id: str
    mission_run_id: str
    confirmation_type: str
    status: str
    payload: dict[str, Any]
    resolved_by: str | None = None
    decision: str | None = None


class PermissionPropagator:
    def allows(
        self,
        user_snapshot: PermissionSnapshot,
        mission_policy: dict[str, Any],
        agent_policy: dict[str, Any],
        tool_id: str,
        *,
        tool_definition: ToolDefinition | None = None,
    ) -> bool:
        if not user_snapshot.allowed_tool_ids:
            return False
        allowed = set(user_snapshot.allowed_tool_ids)
        mission_allowed = set(mission_policy.get("allowed_tool_ids", []))
        agent_allowed = set(agent_policy.get("allowed_tool_ids", []))
        if not self._matches(tool_id, allowed) or (
            mission_allowed and not self._matches(tool_id, mission_allowed)
        ):
            return False
        if agent_allowed and not self._matches(tool_id, agent_allowed):
            return False
        if tool_definition and not tool_definition.enabled:
            return False
        if tool_definition and tool_definition.permissions:
            granted = set(user_snapshot.permissions)
            if "*" not in granted and not set(tool_definition.permissions).issubset(granted):
                return False
        return True

    @staticmethod
    def _matches(tool_id: str, allowed: set[str]) -> bool:
        return tool_id in allowed or any(
            item.endswith("*") and tool_id.startswith(item[:-1]) for item in allowed
        )

    def require_current(
        self,
        planned: PermissionSnapshot,
        current: PermissionSnapshot,
        tool_id: str,
    ) -> None:
        if (
            planned.user_id != current.user_id
            or planned.organization_id != current.organization_id
            or planned.project_id != current.project_id
            or planned.permission_version != current.permission_version
            or tool_id not in current.allowed_tool_ids
        ):
            raise PermissionError("current permission no longer satisfies Mission plan")

    @staticmethod
    def tool_confirmation_satisfied(
        tool: ToolDefinition,
        frozen: ToolConfirmationSnapshot | None,
        submitted: ToolConfirmationSnapshot | None,
    ) -> bool:
        if not (tool.requires_confirmation or tool.risk_level in {"high", "critical"}):
            return True
        if frozen is None or submitted is None:
            return False
        return frozen == submitted


class MissionConfirmationService:
    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def request(
        self, mission_run_id: str, confirmation_type: str, payload: dict[str, Any]
    ) -> MissionConfirmationRecord:
        with self.session_factory() as session:
            row = MissionConfirmation(
                id=f"mission_confirmation_{uuid4().hex[:24]}",
                mission_run_id=mission_run_id,
                confirmation_type=confirmation_type,
                status="pending",
                payload_json=payload,
                snapshot_json={},
                requested_at=datetime.now(UTC),
            )
            session.add(row)
            session.commit()
            return self._record(row)

    def resolve(
        self,
        confirmation_id: str,
        *,
        approved: bool,
        authenticated_user_id: str | None,
        comment: str | None = None,
    ) -> MissionConfirmationRecord:
        if not authenticated_user_id:
            raise ConfirmationSecurityError("confirmation requires authenticated user action")
        with self.session_factory() as session:
            row = session.get(MissionConfirmation, confirmation_id)
            if row is None:
                raise ConfirmationSecurityError("confirmation not found")
            if row.status != "pending":
                raise ConfirmationSecurityError("confirmation is already resolved")
            row.status = "approved" if approved else "rejected"
            row.decision = "approve" if approved else "reject"
            row.resolved_by = authenticated_user_id
            row.comment = comment
            row.resolved_at = datetime.now(UTC)
            session.commit()
            return self._record(row)

    @staticmethod
    def _record(row: MissionConfirmation) -> MissionConfirmationRecord:
        return MissionConfirmationRecord(
            id=row.id,
            mission_run_id=row.mission_run_id,
            confirmation_type=row.confirmation_type,
            status=row.status,
            payload=row.payload_json,
            resolved_by=row.resolved_by,
            decision=row.decision,
        )
