from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.mission.context import ContextRef
from app.mission.plan import MissionPlan
from app.mission.resolver import MissionResolution
from app.mission.specialized import AgentToolCall


class MissionResolveRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    project_id: str = Field(min_length=1, max_length=64)


class MissionCreateRequest(BaseModel):
    plan: MissionPlan
    mission_id: str | None = Field(default=None, max_length=96)
    run_id: str | None = Field(default=None, max_length=96)
    title: str | None = Field(default=None, max_length=255)


class MissionStartRequest(BaseModel):
    calls_by_step: dict[str, list[AgentToolCall]] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    # Kept as an optional compatibility field.  The API ignores client
    # supplied permissions and derives the effective snapshot server-side.
    permission_snapshot: dict[str, Any] = Field(default_factory=dict)
    input_refs_by_step: dict[str, list[ContextRef]] = Field(default_factory=dict)


class MissionRetryRequest(BaseModel):
    """Retry only durable failed Mission steps.

    A step that ended in ``MISSION_UNKNOWN_OUTCOME`` is deliberately not
    retryable through this endpoint. It needs an explicit reconciliation
    decision because the remote side effect may already have happened.
    """

    step_id: str | None = Field(default=None, min_length=1, max_length=96)


class MissionEvidencePanelData(BaseModel):
    """Durable evidence/context snapshot consumed by the Mission UI."""

    run_id: str
    project_id: str
    context_items: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    budget_usage: dict[str, int] = Field(default_factory=dict)


class MissionResolutionRead(BaseModel):
    classification: str
    capabilities: list[str]
    reason: str
    requires_human_gate: bool

    @classmethod
    def from_resolution(cls, resolution: MissionResolution) -> MissionResolutionRead:
        return cls(
            classification=resolution.classification,
            capabilities=resolution.capabilities,
            reason=resolution.reason_summary,
            requires_human_gate=resolution.human_gate,
        )
