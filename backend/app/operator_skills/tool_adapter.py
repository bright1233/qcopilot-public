from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.operator_skills.schemas import SkillExecutionRequest, SkillPlan, SkillPlanRequest
from app.operator_skills.service import operator_skill_service
from app.tools.schemas import ToolContext
from app.workflow.schemas import LayerDescriptor


class OperatorSkillPlanInput(BaseModel):
    message: str = Field(min_length=1)
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)


class OperatorSkillExecuteInput(BaseModel):
    plan: SkillPlan
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    confirmed: bool = False


async def operator_skill_plan_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = OperatorSkillPlanInput.model_validate(params)
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal=parsed.message,
            project_id=context.project_id or "",
            selected_layers=parsed.selected_layers,
            parameters=parsed.parameters,
        ),
        user_id=context.user_id or "system",
        permissions=set(context.permissions) if context.permissions else None,
    )
    return plan.model_dump(mode="json")


async def operator_skill_execute_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = OperatorSkillExecuteInput.model_validate(params)
    result = await operator_skill_service.execute(
        SkillExecutionRequest(
            plan=parsed.plan,
            selected_layers=parsed.selected_layers,
            confirmed=parsed.confirmed or bool(context.metadata.get("confirmed")),
            task_id=context.task_id,
        ),
        permissions=set(context.permissions) if context.permissions else None,
    )
    return result.model_dump(mode="json")


def register_operator_skill_tools(registry: Any) -> None:
    from app.tools.schemas import ToolDefinition

    registry.register(
        ToolDefinition(
            name="operator.skill.plan",
            display_name="领域算子 Skill 规划",
            description="识别地质建模或空间分析任务，补全参数并生成已校验的任务级工作流。",
            category="workflow",
            risk_level="low",
            requires_confirmation=False,
            allowed_modes=["auto", "workflow"],
            tags=["operator", "skill", "geology", "spatial"],
            side_effect="none",
            idempotent=True,
            workflow_compatible=True,
            permissions=["workflow.write"],
            source_type="internal",
        ),
        operator_skill_plan_handler,
        OperatorSkillPlanInput,
    )
    registry.register(
        ToolDefinition(
            name="operator.skill.execute",
            display_name="领域算子 Skill 执行",
            description="执行已校验并经用户确认的地质建模或空间分析 Skill 计划。",
            category="workflow",
            risk_level="medium",
            requires_confirmation=True,
            allowed_modes=["auto", "workflow"],
            tags=["operator", "skill", "execution"],
            side_effect="creates_artifact",
            idempotent=False,
            workflow_compatible=True,
            permissions=["workflow.execute"],
            source_type="internal",
        ),
        operator_skill_execute_handler,
        OperatorSkillExecuteInput,
    )
