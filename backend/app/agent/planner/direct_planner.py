import re
from uuid import uuid4

from app.agent.planner.plan_schema import PlanStep, TaskPlan
from app.agent.router.route_schema import RouteResult
from app.tools.registry import ToolRegistry, build_default_registry


def _final_step(depends_on: list[str], order: int = 2) -> PlanStep:
    return PlanStep(
        id=f"step_{order}",
        order=order,
        action="synthesize",
        capability="general_chat",
        tool_name="system.final_answer",
        description="汇总工具结果并生成面向用户的回答。",
        depends_on=depends_on,
        output_key="final_answer",
    )


def _build_mcp_plan(message: str, route: RouteResult, registry: ToolRegistry) -> TaskPlan:
    candidates = registry.filter(categories={"mcp"}, mode="mcp", enabled_only=True)
    if candidates:
        text = message.lower()
        ranked = sorted(
            candidates,
            key=lambda item: (
                0
                if any(
                    token in text
                    for token in (
                        item.name.lower(),
                        item.display_name.lower(),
                        (item.remote_tool_name or "").lower(),
                    )
                )
                else 1,
                0 if item.side_effect in {"none", "read", "readonly"} else 1,
                item.name,
            ),
        )
        selected = ranked[0]
        inputs = {"message": message}
        # Only extract explicitly labelled user values for the known test/demo
        # schemas; project scope is injected from the authenticated task.
        for field in selected.input_schema.get("required", []):
            if field == "project_id":
                continue
            match = re.search(
                rf"{re.escape(field)}\s*(?:=|：|:)\s*([A-Za-z0-9_.-]+)",
                message,
                flags=re.IGNORECASE,
            )
            if match:
                inputs[field] = match.group(1)
        step = PlanStep(
            id="step_1",
            order=1,
            action="mcp_tool_call",
            capability="mcp",
            tool_name=selected.name,
            description=f"调用已审核的外部 MCP 工具：{selected.display_name}。",
            inputs=inputs,
            output_key="mcp_result",
            requires_confirmation=selected.requires_confirmation
            or selected.risk_level in {"high", "critical"},
            risk_level=selected.risk_level,
        )
        return TaskPlan(
            plan_id=f"plan_{uuid4().hex[:12]}",
            goal=message,
            summary="仅从 Existing Tool Registry 选择已审核的 MCP Tool。",
            steps=[step, _final_step([step.id])],
            # MCPExecutionService creates the persisted waiting_user snapshot;
            # do not create a second generic plan confirmation that could lose
            # the frozen MCP execution id.
            requires_confirmation=False,
            estimated_complexity="low",
            metadata={"route_intent": route.intent, "mcp": True},
        )
    return build_direct_plan(message, route.model_copy(update={"intent": "general_chat"}))


def build_direct_plan(
    message: str, route: RouteResult, registry: ToolRegistry | None = None
) -> TaskPlan:
    if route.intent == "mcp":
        return _build_mcp_plan(message, route, registry or build_default_registry())
    intent_to_tool = {
        "general_chat": "chat.answer",
        "data_query": "data.query",
        "knowledge_rag": "rag.search",
        "report": "report.plan",
        "mcp": "system.final_answer",
        "workflow": "workflow.generate",
    }
    tool = intent_to_tool.get(route.intent, "chat.answer")
    first = PlanStep(
        id="step_1",
        order=1,
        action=route.intent,
        capability=route.intent,
        tool_name=tool,
        description=f"执行{route.intent}能力。",
        inputs=(
            {"user_request": message}
            if tool == "report.plan"
            else {"message": message}
        ),
        output_key="tool_result",
        requires_confirmation=tool == "workflow.generate",
        risk_level="medium" if "workflow" in tool else "low",
    )
    # General chat already returns a validated, source-labelled answer from
    # chat.answer.  Do not send it through a second synthesizer call: the
    # extra call duplicates the UI status cards and, when it fails, can hide a
    # valid answer behind the generic "已完成任务" fallback.
    if route.intent == "general_chat":
        return TaskPlan(
            plan_id=f"plan_{uuid4().hex[:12]}",
            goal=message,
            summary="直接执行受控智能问答并返回已校验回答。",
            steps=[first],
            requires_confirmation=False,
            estimated_complexity="low",
            metadata={"route_intent": route.intent, "direct": True},
        )
    return TaskPlan(
        plan_id=f"plan_{uuid4().hex[:12]}",
        goal=message,
        summary="直接执行单一能力并汇总结果。",
        steps=[first, _final_step([first.id])],
        requires_confirmation=first.requires_confirmation,
        estimated_complexity="low",
        metadata={"route_intent": route.intent, "direct": True},
    )
