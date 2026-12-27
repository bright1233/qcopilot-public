from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["low", "medium", "high", "critical"]


class PlanStep(BaseModel):
    id: str
    order: int
    action: str
    capability: str
    tool_name: str | None = None
    description: str
    depends_on: list[str] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)
    input_bindings: dict[str, str] = Field(default_factory=dict)
    output_key: str | None = None
    requires_confirmation: bool = False
    risk_level: RiskLevel = "low"


class TaskPlan(BaseModel):
    plan_id: str
    goal: str
    summary: str
    steps: list[PlanStep]
    requires_confirmation: bool = False
    estimated_complexity: Literal["low", "medium", "high"]
    metadata: dict[str, Any] = Field(default_factory=dict)
