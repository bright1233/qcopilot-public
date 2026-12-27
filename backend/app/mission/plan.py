from __future__ import annotations

from collections import deque
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.mission.agents import AgentPolicy, AgentRegistry, UnknownAgentError
from app.tools.registry import ToolRegistry

MissionStepType = Literal[
    "data",
    "knowledge",
    "gis",
    "mcp",
    "report",
    "decision",
    "human_review",
    "finalize",
]


class MissionStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=96)
    step_type: MissionStepType
    agent_id: str = Field(min_length=1, max_length=64)
    goal: str = Field(min_length=1, max_length=4000)
    dependencies: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    input_refs: list[str] = Field(default_factory=list)
    output_contract: dict[str, Any] = Field(min_length=1)
    evidence_policy: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    confirmation_policy: dict[str, Any] = Field(default_factory=dict)
    condition: dict[str, Any] | None = None
    optional: bool = False

    @model_validator(mode="after")
    def reject_duplicate_dependencies(self) -> MissionStep:
        if len(self.dependencies) != len(set(self.dependencies)):
            raise ValueError("step dependencies must be unique")
        return self


class MissionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_goal: str = Field(min_length=1, max_length=4000)
    project_id: str = Field(min_length=1, max_length=64)
    plan_version: int = Field(default=1, ge=1)
    steps: list[MissionStep] = Field(min_length=1, max_length=32)
    budget: dict[str, Any] = Field(min_length=1)
    confirmation_policy: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MissionPlanValidationResult(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    ordered_step_ids: list[str] = Field(default_factory=list)


class MissionPlanRepairResult(BaseModel):
    status: Literal["repaired", "valid", "planning_failed"]
    plan: MissionPlan
    attempts: int = Field(ge=0)
    validation: MissionPlanValidationResult


class MissionPlanValidator:
    _CONDITION_OPERATORS = {
        "equals",
        "not_equals",
        "gt",
        "gte",
        "lt",
        "lte",
        "contains",
        "exists",
        "count_gt",
    }

    def __init__(
        self,
        tool_registry: ToolRegistry,
        agent_registry: AgentRegistry,
        *,
        max_steps: int = 32,
    ) -> None:
        self.tool_registry = tool_registry
        self.agent_registry = agent_registry
        self.max_steps = max_steps

    def validate(
        self, plan: MissionPlan, *, expected_project_id: str | None = None
    ) -> MissionPlanValidationResult:
        errors: list[str] = []
        warnings: list[str] = []
        if len(plan.steps) > self.max_steps:
            errors.append(f"计划步骤数超过上限 {self.max_steps}。")
        if expected_project_id is not None and plan.project_id != expected_project_id:
            errors.append("计划 project scope 与当前项目不一致。")
        step_ids = [step.step_id for step in plan.steps]
        steps = {step.step_id: step for step in plan.steps}
        if len(steps) != len(step_ids):
            errors.append("计划包含重复的 Step ID。")
        for step in plan.steps:
            self._validate_step(step, plan, steps, errors, warnings)
        ordered = self._topological_order(plan)
        if len(ordered) != len(plan.steps):
            errors.append("计划依赖关系存在环。")
        if not plan.budget:
            errors.append("计划缺少 Mission Budget。")
        return MissionPlanValidationResult(
            valid=not errors,
            errors=errors,
            warnings=warnings,
            ordered_step_ids=ordered,
        )

    def _validate_step(
        self,
        step: MissionStep,
        plan: MissionPlan,
        steps: dict[str, MissionStep],
        errors: list[str],
        warnings: list[str],
    ) -> None:
        policy: AgentPolicy | None = None
        try:
            policy = self.agent_registry.get(step.agent_id)
        except UnknownAgentError as exc:
            errors.append(str(exc))
        missing = [dependency for dependency in step.dependencies if dependency not in steps]
        if missing:
            errors.append(f"{step.step_id} 依赖不存在的步骤：{', '.join(missing)}。")
        if not step.allowed_tools and step.step_type not in {
            "decision",
            "human_review",
            "finalize",
        }:
            errors.append(f"{step.step_id} 未指定 allowed_tools。")
        confirmation_required = bool(plan.confirmation_policy.get("required", False))
        for tool_id in step.allowed_tools:
            try:
                registration = self.tool_registry.get(tool_id)
            except KeyError:
                errors.append(f"{step.step_id} 使用了未注册 Tool：{tool_id}。")
                continue
            definition = registration.definition
            tags = set(definition.tags) | {definition.category}
            if policy is not None and not policy.allows_tool(tool_id, tags=tags):
                errors.append(f"{step.agent_id} 不允许调用 Tool：{tool_id}。")
            if definition.requires_confirmation or definition.risk_level in {"high", "critical"}:
                confirmation_required = True
        if confirmation_required and not (
            plan.confirmation_policy.get("required")
            or step.confirmation_policy.get("required")
        ):
            errors.append(f"{step.step_id} 的高风险/确认 Tool 未声明用户确认。")
        if not step.output_contract.get("type"):
            errors.append(f"{step.step_id} 缺少结构化 output_contract.type。")
        if step.condition:
            operator = step.condition.get("operator")
            if operator not in self._CONDITION_OPERATORS:
                errors.append(f"{step.step_id} 使用了不受支持的条件操作符。")
            if not step.condition.get("fact_ref"):
                errors.append(f"{step.step_id} 条件缺少 fact_ref。")
        for input_ref in step.input_refs:
            if input_ref.startswith("project:") and input_ref.split(":", 1)[1] != plan.project_id:
                errors.append(f"{step.step_id} 引用了跨项目 ContextRef。")
        if step.budget and any(
            isinstance(value, int) and value < 0 for value in step.budget.values()
        ):
            errors.append(f"{step.step_id} budget 不能为负数。")
        if policy is not None and policy.max_tool_calls == 0 and step.allowed_tools:
            warnings.append(f"{step.agent_id} 当前策略不允许 Tool 调用。")

    @staticmethod
    def _topological_order(plan: MissionPlan) -> list[str]:
        steps = {step.step_id: step for step in plan.steps}
        indegree = {step_id: len(step.dependencies) for step_id, step in steps.items()}
        dependents: dict[str, list[str]] = {step_id: [] for step_id in steps}
        for step in plan.steps:
            for dependency in step.dependencies:
                if dependency in dependents:
                    dependents[dependency].append(step.step_id)
        queue = deque(step_id for step_id in steps if indegree[step_id] == 0)
        ordered: list[str] = []
        while queue:
            current = queue.popleft()
            ordered.append(current)
            for dependent in dependents[current]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    queue.append(dependent)
        return ordered


class MissionPlanRepairer:
    def __init__(self, validator: MissionPlanValidator, *, max_repairs: int = 2) -> None:
        self.validator = validator
        self.max_repairs = max_repairs

    def repair(self, plan: MissionPlan) -> MissionPlanRepairResult:
        current = plan
        last = self.validator.validate(current)
        for attempt in range(self.max_repairs + 1):
            if last.valid:
                return MissionPlanRepairResult(
                    status="valid" if attempt == 0 else "repaired",
                    plan=current,
                    attempts=attempt,
                    validation=last,
                )
            repaired = self._rule_repair(current, last)
            if repaired == current:
                break
            current = repaired.model_copy(update={"plan_version": current.plan_version + 1})
            last = self.validator.validate(current)
        return MissionPlanRepairResult(
            status="planning_failed", plan=current, attempts=self.max_repairs, validation=last
        )

    @staticmethod
    def _rule_repair(plan: MissionPlan, result: MissionPlanValidationResult) -> MissionPlan:
        if not any("确认" in error for error in result.errors):
            return plan
        steps = [
            step.model_copy(
                update={
                    "confirmation_policy": {
                        **step.confirmation_policy,
                        "required": True,
                    }
                }
            )
            for step in plan.steps
            if any(
                token in error
                for token in (step.step_id, "Tool", "confirmation")
                for error in result.errors
            )
        ]
        if not steps:
            return plan
        by_id = {step.step_id: step for step in steps}
        return plan.model_copy(
            update={
                "steps": [by_id.get(step.step_id, step) for step in plan.steps],
                "confirmation_policy": {**plan.confirmation_policy, "required": True},
            }
        )
