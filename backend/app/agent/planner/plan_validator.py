from pydantic import BaseModel, Field

from app.agent.planner.plan_schema import TaskPlan
from app.tools.registry import ToolRegistry


class PlanValidationResult(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    ordered_step_ids: list[str] = Field(default_factory=list)


class PlanValidator:
    def __init__(self, registry: ToolRegistry, max_steps: int = 12) -> None:
        self.registry = registry
        self.max_steps = max_steps

    def validate(self, plan: TaskPlan, *, mode: str = "auto") -> PlanValidationResult:
        errors: list[str] = []
        warnings: list[str] = []
        if len(plan.steps) > self.max_steps:
            errors.append(f"计划步骤数超过上限 {self.max_steps}。")

        steps_by_id = {step.id: step for step in plan.steps}
        if len(steps_by_id) != len(plan.steps):
            errors.append("计划包含重复的 Step ID。")

        for step in plan.steps:
            missing_dependencies = [
                dependency for dependency in step.depends_on if dependency not in steps_by_id
            ]
            if missing_dependencies:
                errors.append(f"{step.id} 依赖不存在的步骤：{', '.join(missing_dependencies)}。")
            if not step.tool_name:
                errors.append(f"{step.id} 未指定 Tool。")
                continue
            try:
                registration = self.registry.get(step.tool_name)
            except KeyError:
                errors.append(f"{step.id} 使用了未注册 Tool：{step.tool_name}。")
                continue
            definition = registration.definition
            if mode and definition.allowed_modes and mode not in definition.allowed_modes:
                errors.append(f"{step.id} 的 Tool 不允许在 {mode} 模式执行。")
            if (definition.requires_confirmation or definition.risk_level == "high") and not (
                step.requires_confirmation or plan.requires_confirmation
            ):
                errors.append(f"{step.id} 的高风险/确认 Tool 未声明用户确认。")

            for reference in step.input_bindings.values():
                reference_step = reference.split(".", maxsplit=1)[0]
                if reference_step not in steps_by_id:
                    errors.append(f"{step.id} 的输入绑定引用不存在：{reference}。")
                elif reference_step not in step.depends_on:
                    errors.append(f"{step.id} 的输入绑定未声明依赖：{reference}。")

        ordered_step_ids = self._topological_order(plan)
        if len(ordered_step_ids) != len(plan.steps):
            errors.append("计划依赖关系存在环。")
        if not plan.steps:
            errors.append("计划不能为空。")
        elif not any(not step.depends_on for step in plan.steps):
            errors.append("计划不存在可执行的根步骤。")

        return PlanValidationResult(
            valid=not errors,
            errors=errors,
            warnings=warnings,
            ordered_step_ids=ordered_step_ids,
        )

    @staticmethod
    def _topological_order(plan: TaskPlan) -> list[str]:
        indegree = {step.id: len(step.depends_on) for step in plan.steps}
        dependents: dict[str, list[str]] = {step.id: [] for step in plan.steps}
        for step in plan.steps:
            for dependency in step.depends_on:
                if dependency in dependents:
                    dependents[dependency].append(step.id)
        ready = [step.id for step in plan.steps if indegree[step.id] == 0]
        order: list[str] = []
        while ready:
            current = ready.pop(0)
            order.append(current)
            for dependent in dependents[current]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)
        return order
