from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.workflow.schemas import LayerDescriptor, ValidationResult, WorkflowDefinition

OperatorCategory = Literal[
    "data_input",
    "preprocessing",
    "geological_modeling",
    "spatial_analysis",
    "visualization",
    "quality_control",
]
SkillPlanStatus = Literal["ready", "needs_input", "invalid"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class InvocationConstraints(StrictModel):
    requires_project: bool = True
    requires_confirmation: bool = True
    allowed_modes: list[str] = Field(default_factory=lambda: ["auto", "workflow"])
    max_execution_seconds: int = Field(default=300, ge=1, le=86400)
    max_input_layers: int = Field(default=4, ge=1, le=32)
    supported_geometry_types: list[str] = Field(default_factory=list)
    supported_crs_modes: list[str] = Field(default_factory=list)
    required_permissions: list[str] = Field(default_factory=list)


class OperatorDefinition(StrictModel):
    id: str = Field(min_length=3, max_length=128)
    version: str = "v1"
    mcp_name: str = Field(min_length=3, max_length=128)
    display_name: str
    description: str
    category: OperatorCategory
    workflow_tool_name: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    input_bindings: dict[str, str] = Field(default_factory=dict)
    parameter_names: list[str] = Field(default_factory=list)
    constraints: InvocationConstraints = Field(default_factory=InvocationConstraints)
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True


class SkillDefinition(StrictModel):
    id: str
    version: str = "v1"
    name: str
    description: str
    match_terms: list[str]
    operator_sequence: list[str]
    required_layer_roles: list[str]
    optional_parameters: dict[str, Any] = Field(default_factory=dict)
    expected_checks: list[str] = Field(default_factory=list)
    priority: int = 0
    enabled: bool = True


class ParameterCompletion(StrictModel):
    name: str
    value: Any
    source: Literal["user", "parsed", "layer_metadata", "default"]
    reason: str


class SkillPlanRequest(StrictModel):
    goal: str = Field(min_length=1, max_length=2000)
    project_id: str = Field(min_length=1, max_length=64)
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)


class SkillPlan(StrictModel):
    plan_id: str
    goal: str
    project_id: str
    skill_id: str | None = None
    skill_name: str | None = None
    confidence: float = Field(default=0, ge=0, le=1)
    status: SkillPlanStatus
    workflow: WorkflowDefinition | None = None
    validation: ValidationResult | None = None
    parameter_completions: list[ParameterCompletion] = Field(default_factory=list)
    resolved_layer_roles: dict[str, str] = Field(default_factory=dict)
    missing_inputs: list[str] = Field(default_factory=list)
    expected_checks: list[str] = Field(default_factory=list)
    requires_confirmation: bool = True
    messages: list[str] = Field(default_factory=list)


class SkillExecutionRequest(StrictModel):
    plan: SkillPlan
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    confirmed: bool = False
    task_id: str | None = None


class InspectionCheck(StrictModel):
    name: str
    passed: bool
    message: str


class SkillExecutionResult(StrictModel):
    plan_id: str
    skill_id: str
    run_id: str
    status: str
    checks: list[InspectionCheck]
    artifacts: dict[str, Any] = Field(default_factory=dict)
    layers: list[LayerDescriptor] = Field(default_factory=list)
    error: str | None = None


class OperatorExecutionRequest(StrictModel):
    project_id: str = Field(min_length=1, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    mode: str = "workflow"
    confirmed: bool = False
    task_id: str | None = None


class EvaluationCase(StrictModel):
    id: str
    goal: str
    project_id: str
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_skill_id: str | None = None


class EvaluationCaseResult(StrictModel):
    id: str
    recognized: bool
    ready: bool
    expected_skill_id: str | None = None
    actual_skill_id: str | None = None
    correct_skill: bool | None = None
    missing_inputs: list[str] = Field(default_factory=list)


class EvaluationReport(StrictModel):
    total: int
    recognized: int
    ready: int
    correct_skill: int
    recognition_rate: float
    planning_success_rate: float
    skill_accuracy: float
    cases: list[EvaluationCaseResult]
