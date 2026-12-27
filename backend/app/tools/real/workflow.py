from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.tools.schemas import ToolContext
from app.workflow.schemas import LayerDescriptor, WorkflowDefinition
from app.workflow.service import workflow_service


class WorkflowSearchInput(BaseModel):
    query: str = ""
    tool_sequence: list[str] = Field(default_factory=list)


class WorkflowGenerateInput(BaseModel):
    message: str = Field(min_length=1)
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    preferred_workflow_id: str | None = Field(default=None, max_length=64)


class WorkflowExecuteInput(BaseModel):
    workflow: dict[str, Any]
    confirmed: bool = False
    selected_layers: list[LayerDescriptor] = Field(default_factory=list)
    input_values: dict[str, Any] = Field(default_factory=dict)


async def workflow_search_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    parsed = WorkflowSearchInput.model_validate(params)
    published = workflow_service.planner._published_records(context.project_id or "")
    search = workflow_service.search.__class__([item["definition"] for item in published])
    matches = search.search(
        parsed.query,
        project_id=context.project_id,
        tool_sequence=parsed.tool_sequence,
    )
    return {
        "items": [
            {"workflow": item.workflow.model_dump(), "score": item.score, "reasons": item.reasons}
            for item in matches
        ]
    }


async def workflow_generate_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    settings = get_settings()
    parsed = WorkflowGenerateInput.model_validate(params)
    result = await workflow_service.plan(
        parsed.message,
        project_id=context.project_id,
        selected_layers=parsed.selected_layers,
        user_id=context.user_id or "system",
        permissions=set(context.permissions) if context.permissions else None,
        conversation_id=context.conversation_id,
        preferred_workflow_id=parsed.preferred_workflow_id,
    )
    response = {
        "status": result.status,
        "goal": parsed.message,
        "source": result.source,
        "workflow": result.workflow.model_dump() if result.workflow else None,
        "validation": result.validation.model_dump() if result.validation else None,
        "requires_confirmation": bool(result.workflow),
        "repair_attempts": result.repair_attempts,
        "reused_workflow_id": result.selected_workflow_id,
        "reused_workflow_version": result.selected_workflow_version,
        "candidates": [item.model_dump() for item in result.candidates],
        "missing_inputs": result.missing_inputs,
        "questions": result.questions,
        "assumptions": result.assumptions,
        "message": result.message,
        "planning_engine": result.planning_engine,
        "planning_audit_id": result.planning_audit_id,
    }
    # Compatibility telemetry for clients that still display the historical
    # domain-skill explanation.  It is intentionally not a routing branch:
    # the returned workflow always comes from WorkflowPlanningService's
    # published-reuse/LLM-tool-catalog decision.
    if parsed.selected_layers and not settings.is_production_runtime:
        try:
            from app.operator_skills.schemas import SkillPlanRequest
            from app.operator_skills.service import operator_skill_service

            compatibility_plan = operator_skill_service.plan(
                SkillPlanRequest(
                    goal=parsed.message,
                    project_id=context.project_id or "",
                    selected_layers=parsed.selected_layers,
                ),
                user_id=context.user_id or "system",
                permissions=set(context.permissions) if context.permissions else None,
            )
            if compatibility_plan.status == "ready":
                response["skill_plan"] = compatibility_plan.model_dump()
        except Exception:
            # Skill metadata is best-effort and must never block workflow
            # planning or change its selected source.
            pass
    return response


async def workflow_execute_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    parsed = WorkflowExecuteInput.model_validate(params)
    definition = WorkflowDefinition.model_validate(parsed.workflow)
    run = await workflow_service.execute(
        definition,
        project_id=context.project_id,
        layers=parsed.selected_layers,
        input_values=parsed.input_values,
        permissions=set(context.permissions) if context.permissions else None,
        confirmed=parsed.confirmed,
        task_id=context.task_id,
    )
    return {
        "run_id": run.id,
        "status": run.status,
        "progress": run.progress,
        "node_statuses": run.node_statuses,
        "artifacts": run.artifacts,
        "layers": [item.model_dump() for item in run.layers],
        "error": run.error,
    }
