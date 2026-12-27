"""Shared, scope-aware contracts for the multi-agent runtime.

Mission and Report already have durable domain contracts.  These models are
the smaller transport contract used when a LangGraph node delegates work to a
LangChain agent or a deterministic domain runtime.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.mission.agents import AgentPolicy
from app.tools.schemas import ToolDefinition as ToolSpec

AgentStatus = Literal[
    "completed",
    "failed",
    "waiting_user",
    "waiting_dependency",
    "cancelled",
]


class AgentBudget(BaseModel):
    """Hard limits for one agent invocation; zero means the capability is disabled."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_llm_calls: int = Field(default=8, ge=0)
    max_input_tokens: int = Field(default=40_000, ge=0)
    max_memory_tokens: int = Field(default=4_000, ge=0)
    max_output_tokens: int = Field(default=12_000, ge=0)
    max_tool_calls: int = Field(default=8, ge=0)
    max_retries: int = Field(default=1, ge=0)
    max_duration_seconds: int = Field(default=300, ge=1, le=86_400)


class AgentUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    memory_tokens: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)


class AgentContext(BaseModel):
    """Trusted identity, permission and budget context passed to a single Agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1, max_length=96)
    agent_run_id: str = Field(min_length=1, max_length=96)
    agent_id: str = Field(min_length=1, max_length=64)
    task_id: str = Field(min_length=1, max_length=96)
    project_id: str = Field(min_length=1, max_length=64)
    user_id: str | None = Field(default=None, max_length=96)
    conversation_id: str | None = Field(default=None, max_length=96)
    parent_run_id: str | None = Field(default=None, max_length=96)
    trace_id: str = Field(min_length=1, max_length=128)
    allowed_tool_ids: tuple[str, ...] = ()
    permission_snapshot: dict[str, Any] = Field(default_factory=dict)
    memory_refs: tuple[dict[str, Any], ...] = ()
    memory_context: tuple[dict[str, Any], ...] = ()
    memory_digest: str | None = None
    memory_policy_version: str = "memory-policy-v1"
    budget: AgentBudget = Field(default_factory=AgentBudget)
    confirmed: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_scope_and_tools(self) -> AgentContext:
        permission_project = self.permission_snapshot.get("project_id")
        if permission_project is not None and str(permission_project) != self.project_id:
            raise ValueError("permission snapshot project scope mismatch")
        if len(self.allowed_tool_ids) != len(set(self.allowed_tool_ids)):
            raise ValueError("allowed_tool_ids must be unique")
        return self


class EvidenceRef(BaseModel):
    """Reference to a query, document citation or workflow result used by an Agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_type: str = Field(min_length=1, max_length=64)
    source_id: str = Field(min_length=1, max_length=255)
    project_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=96)
    locator: str | None = Field(default=None, max_length=1000)
    source_version: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ArtifactRef(BaseModel):
    """Reference to a file, report, map layer or other durable output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_type: str = Field(min_length=1, max_length=64)
    artifact_id: str = Field(min_length=1, max_length=255)
    project_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=96)
    name: str | None = Field(default=None, max_length=255)
    media_type: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    """Typed output boundary shared by LangChain agents and existing runtimes."""

    model_config = ConfigDict(extra="forbid")

    status: AgentStatus
    run_id: str = Field(min_length=1, max_length=96)
    agent_run_id: str = Field(min_length=1, max_length=96)
    agent_id: str = Field(min_length=1, max_length=64)
    summary: str = Field(default="", max_length=4000)
    output: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    usage: AgentUsage = Field(default_factory=AgentUsage)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def validate_result_refs(self) -> AgentResult:
        refs = [*self.evidence_refs, *self.artifact_refs]
        project_ids = {ref.project_id for ref in refs}
        if len(project_ids) > 1:
            raise ValueError("result references cross project scope")
        for ref in refs:
            if ref.run_id != self.run_id:
                raise ValueError("result reference belongs to another run")
        if self.status == "failed" and not self.errors:
            raise ValueError("failed AgentResult must contain an error")
        return self


class EventEnvelope(BaseModel):
    """Versioned event shared by SSE, trace persistence and task center."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=1, max_length=128)
    schema_version: int = Field(default=1, ge=1)
    run_id: str = Field(min_length=1, max_length=96)
    task_id: str = Field(min_length=1, max_length=96)
    agent_run_id: str | None = Field(default=None, max_length=96)
    agent_id: str | None = Field(default=None, max_length=64)
    sequence: int | None = Field(default=None, ge=0)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    data: dict[str, Any] = Field(default_factory=dict)


class AgentTrace(BaseModel):
    """Trace projection for one Agent invocation, excluding private reasoning."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=96)
    agent_run_id: str = Field(min_length=1, max_length=96)
    agent_id: str = Field(min_length=1, max_length=64)
    parent_run_id: str | None = Field(default=None, max_length=96)
    provider: str | None = None
    model: str | None = None
    status: AgentStatus
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    usage: AgentUsage = Field(default_factory=AgentUsage)
    tool_ids: list[str] = Field(default_factory=list)
    error_code: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "AgentBudget",
    "AgentContext",
    "AgentPolicy",
    "AgentResult",
    "AgentTrace",
    "AgentUsage",
    "ArtifactRef",
    "EvidenceRef",
    "EventEnvelope",
    "ToolSpec",
]
