from typing import Any, Literal

from pydantic import BaseModel, Field

CopilotMode = Literal["auto", "chat", "query", "rag", "workflow", "report", "mcp"]
RouteDomain = Literal[
    "direct_tool", "data_query", "rag", "gis_workflow", "report", "mcp",
    "mission_async", "clarification",
]
ExecutionMode = Literal[
    "direct", "agent_team", "plan_and_execute", "async_worker", "clarification",
]
IntentType = Literal[
    "general_chat",
    "data_query",
    "knowledge_rag",
    "workflow",
    "report",
    "mcp",
    "file_analysis",
    "mixed",
]


class ResolvedMode(BaseModel):
    requested_mode: CopilotMode
    effective_mode: CopilotMode
    is_auto: bool


class RouteResult(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0, le=1)
    is_complex: bool
    requires_planning: bool
    candidate_capabilities: list[str] = Field(default_factory=list)
    entities: dict[str, Any] = Field(default_factory=dict)
    reason_summary: str = Field(min_length=1, max_length=240)
    needs_user_clarification: bool = False
    clarification_question: str | None = None


class RouteDecision(BaseModel):
    """Stable runtime decision emitted by the top-level Supervisor."""

    domain: RouteDomain
    execution_mode: ExecutionMode
    confidence: float = Field(ge=0, le=1)
    needs_user_clarification: bool = False
    clarification_question: str | None = None
    requires_confirmation: bool = False
    mission_required: bool = False
    domain_run_type: str = "inline"
    reason_codes: list[str] = Field(default_factory=list)
    # ``policy_version`` is the canonical contract field.  ``route_version``
    # remains as a compatibility field for older checkpoints and clients.
    policy_version: str = "route-policy-v1"
    route_version: str = "route-policy-v1"
