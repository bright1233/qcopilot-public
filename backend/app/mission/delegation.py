from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.mission.agents import AgentRegistry, UnknownAgentError
from app.mission.context import ContextRef
from app.tools.registry import ToolRegistry


class DelegationContractError(ValueError):
    """Raised when a Delegation crosses Agent, Tool, Project or Budget scope."""


class DelegationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delegation_id: str = Field(min_length=1, max_length=96)
    mission_run_id: str = Field(min_length=1, max_length=96)
    step_id: str = Field(min_length=1, max_length=96)
    agent_id: str = Field(min_length=1, max_length=64)
    goal: str = Field(min_length=1, max_length=4000)
    project_id: str = Field(min_length=1, max_length=64)
    input_refs: list[ContextRef] = Field(default_factory=list)
    allowed_tool_ids: list[str] = Field(default_factory=list)
    expected_output_schema: dict[str, Any] = Field(min_length=1)
    evidence_requirements: list[str] = Field(default_factory=list)
    artifact_requirements: list[str] = Field(default_factory=list)
    permission_snapshot: dict[str, Any] = Field(min_length=1)
    budget: dict[str, Any] = Field(min_length=1)
    timeout_seconds: int = Field(default=300, ge=1, le=86400)
    retry_policy: dict[str, Any] = Field(default_factory=dict)


class DelegationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "failed", "waiting_user", "waiting_dependency", "cancelled"]
    summary: str = Field(default="", max_length=4000)
    facts: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    artifact_refs: list[str] = Field(default_factory=list)
    tool_execution_refs: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    cost: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = Field(default=0, ge=0)


class DelegationValidation(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    allowed_tool_ids: list[str] = Field(default_factory=list)


class DelegationValidator:
    def __init__(self, tool_registry: ToolRegistry, agent_registry: AgentRegistry) -> None:
        self.tool_registry = tool_registry
        self.agent_registry = agent_registry

    def validate(self, request: DelegationRequest) -> DelegationValidation:
        errors: list[str] = []
        try:
            policy = self.agent_registry.get(request.agent_id)
        except UnknownAgentError as exc:
            errors.append(str(exc))
            policy = None
        if request.permission_snapshot.get("project_id") != request.project_id:
            errors.append("permission snapshot project scope mismatch")
        permitted_by_snapshot = set(request.permission_snapshot.get("allowed_tool_ids", []))
        granted_permissions = set(request.permission_snapshot.get("permissions", []))
        if not request.expected_output_schema.get("type"):
            errors.append("expected_output_schema.type is required")
        for ref in request.input_refs:
            if ref.project_id != request.project_id or ref.mission_run_id != request.mission_run_id:
                errors.append("input ContextRef crosses project or Mission run scope")
        if policy is not None:
            if len(request.allowed_tool_ids) > policy.max_tool_calls:
                errors.append("delegation tool count exceeds Agent policy")
        for tool_id in request.allowed_tool_ids:
            try:
                definition = self.tool_registry.get(tool_id).definition
            except KeyError:
                errors.append(f"unregistered Tool: {tool_id}")
                continue
            if policy is not None and not policy.allows_tool(
                tool_id, tags=set(definition.tags) | {definition.category}
            ):
                errors.append(f"Agent is not allowed to call Tool: {tool_id}")
            if permitted_by_snapshot and tool_id not in permitted_by_snapshot:
                errors.append(f"permission snapshot denies Tool: {tool_id}")
            if definition.permissions and "*" not in granted_permissions and not set(
                definition.permissions
            ).issubset(granted_permissions):
                errors.append(f"user permissions deny Tool: {tool_id}")
        max_retries = int(request.retry_policy.get("max_retries", 0))
        if policy is not None and max_retries > policy.max_retries:
            errors.append("delegation retry policy exceeds Agent policy")
        return DelegationValidation(
            valid=not errors,
            errors=errors,
            allowed_tool_ids=list(request.allowed_tool_ids) if not errors else [],
        )

    def require_valid(self, request: DelegationRequest) -> DelegationValidation:
        result = self.validate(request)
        if not result.valid:
            raise DelegationContractError("; ".join(result.errors))
        return result
