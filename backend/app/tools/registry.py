from __future__ import annotations

import builtins
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.rag.engine import RagSearchRequest
from app.tools.real.chat import ChatAnswerInput, FinalAnswerInput, build_chat_handlers
from app.tools.real.data_query import DataQueryInput, data_query_handler
from app.tools.real.rag_search import rag_search_handler
from app.tools.real.report import (
    ReportExportInput,
    ReportGenerateInput,
    ReportPlanInput,
    ReportResumeInput,
    ReportSearchTemplateInput,
    report_export_handler,
    report_generate_handler,
    report_plan_handler,
    report_resume_handler,
    report_search_template_handler,
)
from app.tools.real.workflow import (
    WorkflowExecuteInput,
    WorkflowGenerateInput,
    WorkflowSearchInput,
    workflow_execute_handler,
    workflow_generate_handler,
    workflow_search_handler,
)
from app.tools.schemas import AnyToolInput, ToolDefinition

logger = logging.getLogger(__name__)

ToolHandler = Callable[[dict[str, Any], Any], Awaitable[Any]]


@dataclass(frozen=True)
class ToolRegistration:
    definition: ToolDefinition
    handler: ToolHandler
    input_model: type[BaseModel]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolRegistration] = {}

    def register(
        self,
        definition: ToolDefinition,
        handler: ToolHandler,
        input_model: type[BaseModel] = AnyToolInput,
    ) -> None:
        if definition.name in self._tools:
            raise ValueError(f"Tool already registered: {definition.name}")
        if not definition.input_schema:
            definition = definition.model_copy(
                update={"input_schema": input_model.model_json_schema()}
            )
        self._tools[definition.name] = ToolRegistration(definition, handler, input_model)

    def get(self, name: str) -> ToolRegistration:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"Tool not registered: {name}") from exc

    def list_ids(self) -> list[str]:
        """Return stable IDs for bounded Agent/Planner contract checks."""

        return sorted(self._tools)

    def list(self, *, enabled_only: bool = False) -> builtins.list[ToolDefinition]:
        values = [registration.definition for registration in self._tools.values()]
        if enabled_only:
            values = [definition for definition in values if definition.enabled]
        return values

    def filter(
        self,
        *,
        categories: set[str] | None = None,
        mode: str | None = None,
        enabled_only: bool = True,
    ) -> builtins.list[ToolDefinition]:
        result = []
        for definition in self.list(enabled_only=enabled_only):
            if categories and definition.category not in categories:
                continue
            if mode and definition.allowed_modes and mode not in definition.allowed_modes:
                continue
            result.append(definition)
        return result


async def _mock_handler(params: dict[str, Any], context: Any) -> dict[str, Any]:
    tool_name = context.metadata.get("tool_name", "mock.tool")
    if tool_name == "data.query":
        return {
            "result_id": f"result_{context.task_id}",
            "title": "胶东成矿概率 > 0.6",
            "result_type": "layer",
            "layer": {
                "id": f"ai_layer_{context.task_id[-8:]}",
                "name": "成矿概率>0.6区域",
                "type": "vector",
                "geometry_type": "Polygon",
                "visible": True,
                "source": "mock",
                "is_ai": True,
            },
            "statistics": {"count": 128, "area_km2": 1286.35, "min": 0.6, "max": 0.97},
        }
    if tool_name == "data.layer.search":
        return {"layers": [{"id": "layer_fault_f1", "name": "断层（F1级）"}]}
    if tool_name.startswith("workflow."):
        return {
            "workflow_id": f"workflow_{context.task_id[-8:]}",
            "title": "断层缓冲与 Au 异常叠加（Mock）",
            "status": "prepared" if tool_name != "workflow.execute_mock" else "completed",
            "parameters": params,
        }
    if tool_name.startswith("rag."):
        return {
            "citations": [{"id": "citation_001", "title": "胶东区域地质调查报告"}],
            "summary": "胶东控矿因素与区域构造、岩浆热液活动相关（Mock）。",
        }
    if tool_name.startswith("report."):
        return {"report_id": f"report_{context.task_id[-8:]}", "status": "prepared"}
    if tool_name.startswith("mcp."):
        return {"server": "QGIS MCP", "tools": ["buffer", "intersection"], "status": "mock"}
    return {"answer": params.get("message", "任务已完成（Mock）。")}


def build_default_registry(
    gateway: Any | None = None,
    *,
    include_demo_tools: bool | None = None,
    settings: Settings | None = None,
) -> ToolRegistry:
    runtime_settings = settings or get_settings()
    registry = ToolRegistry()
    if include_demo_tools is None:
        include_demo_tools = not runtime_settings.is_production_runtime
    if runtime_settings.is_production_runtime and include_demo_tools:
        raise RuntimeError("production runtime cannot register demo tools")
    if gateway is None:
        from app.llm.gateway import llm_gateway

        gateway = llm_gateway
    chat_answer_handler, final_answer_handler = build_chat_handlers(gateway)
    specs = [
        ("chat.answer", "智能问答", "回答一般地质问题", "system", ["auto", "chat"]),
        ("data.query", "数据查询", "查询项目空间数据", "data", ["auto", "query", "workflow"]),
        ("rag.search", "知识库检索", "检索项目知识库并返回可追溯引用", "rag", ["auto", "rag"]),
        (
            "workflow.search",
            "工作流搜索",
            "搜索已有受控 GIS Workflow",
            "workflow",
            ["auto", "workflow"],
        ),
        (
            "workflow.generate",
            "生成工作流",
            "生成待确认的受控 GIS Workflow Draft",
            "workflow",
            ["auto", "workflow"],
        ),
        (
            "workflow.execute",
            "执行工作流",
            "执行已验证且已确认的 GIS Workflow",
            "workflow",
            ["auto", "workflow"],
        ),
        (
            "report.search_template",
            "搜索报告模板",
            "解析已发布的受控报告模板",
            "report",
            ["auto", "report"],
        ),
        (
            "report.plan",
            "规划报告",
            "根据模板、项目数据和受控来源创建持久化报告计划",
            "report",
            ["auto", "report"],
        ),
        (
            "report.generate",
            "生成报告",
            "将持久化报告计划提交给真实 Report Worker",
            "report",
            ["auto", "report"],
        ),
        (
            "report.resume",
            "恢复报告",
            "从等待依赖或重启状态恢复报告运行",
            "report",
            ["auto", "report"],
        ),
        (
            "report.export",
            "导出报告",
            "独立导出受控 DOCX 或 PDF 报告产物",
            "report",
            ["auto", "report"],
        ),
        (
            "system.final_answer",
            "最终回答",
            "汇总任务结果",
            "system",
            ["auto", "chat", "query", "rag", "workflow", "report", "mcp"],
        ),
    ]
    if include_demo_tools:
        specs[2:2] = [
            (
                "data.layer.search",
                "图层搜索",
                "搜索项目图层（Demo）",
                "data",
                ["auto", "query", "workflow"],
            ),
            (
                "workflow.search_mock",
                "工作流搜索",
                "搜索已有工作流（Demo）",
                "workflow",
                ["auto", "workflow"],
            ),
            (
                "workflow.generate_mock",
                "生成工作流",
                "生成待确认工作流（Demo）",
                "workflow",
                ["auto", "workflow"],
            ),
            (
                "workflow.execute_mock",
                "执行工作流",
                "执行已确认工作流（Demo）",
                "workflow",
                ["auto", "workflow"],
            ),
        ]
    required_permissions: dict[str, list[str]] = {
        "chat.answer": ["copilot.use"],
        "system.final_answer": ["copilot.use"],
        "data.query": ["data.read"],
        "data.layer.search": ["layers.read"],
        "rag.search": ["knowledge.read"],
        "workflow.search": ["workflow.read"],
        "workflow.search_mock": ["workflow.read"],
        "workflow.generate": ["workflow.write"],
        "workflow.generate_mock": ["workflow.write"],
        "workflow.execute": ["workflow.execute"],
        "workflow.execute_mock": ["workflow.execute"],
        "report.search_template": ["report.read"],
        "report.plan": ["report.write"],
        "report.generate": ["report.generate"],
        "report.resume": ["report.generate"],
        "report.export": ["report.write"],
    }
    for name, display_name, description, category, modes in specs:
        requires_confirmation = name in {
            "workflow.execute",
            "workflow.generate_mock",
            "workflow.execute_mock",
        }
        risk = "medium" if requires_confirmation else "low"

        if name == "chat.answer":
            handler = chat_answer_handler
            input_model = ChatAnswerInput
        elif name == "system.final_answer":
            handler = final_answer_handler
            input_model = FinalAnswerInput
        elif name == "data.query":
            handler = data_query_handler
            input_model = DataQueryInput
        elif name == "rag.search":
            handler = rag_search_handler
            input_model = RagSearchRequest
        elif name == "workflow.search":
            handler = workflow_search_handler
            input_model = WorkflowSearchInput
        elif name == "workflow.generate":
            handler = workflow_generate_handler
            input_model = WorkflowGenerateInput
        elif name == "workflow.execute":
            handler = workflow_execute_handler
            input_model = WorkflowExecuteInput
        elif name == "report.search_template":
            handler = report_search_template_handler
            input_model = ReportSearchTemplateInput
        elif name == "report.plan":
            handler = report_plan_handler
            input_model = ReportPlanInput
        elif name == "report.generate":
            handler = report_generate_handler
            input_model = ReportGenerateInput
        elif name == "report.resume":
            handler = report_resume_handler
            input_model = ReportResumeInput
        elif name == "report.export":
            handler = report_export_handler
            input_model = ReportExportInput
        else:
            async def mock_handler(
                params: dict[str, Any], context: Any, current_name: str = name
            ):
                context.metadata["tool_name"] = current_name
                return await _mock_handler(params, context)

            handler = mock_handler
            input_model = AnyToolInput

        registry.register(
            ToolDefinition(
                name=name,
                display_name=display_name,
                description=description,
                category=category,
                risk_level=risk,
                requires_confirmation=requires_confirmation,
                allowed_modes=modes,
                tags=(
                    ["mock", category]
                    if name.endswith("_mock") or name == "data.layer.search"
                    else [category]
                ),
                is_demo=name.endswith("_mock") or name == "data.layer.search",
                source_type=(
                    "demo"
                    if name.endswith("_mock") or name == "data.layer.search"
                    else "internal"
                ),
                permissions=required_permissions.get(name, []),
            ),
            handler,
            input_model,
        )
    from app.operator_skills.tool_adapter import register_operator_skill_tools

    register_operator_skill_tools(registry)
    _register_approved_mcp_tools(registry, settings=runtime_settings)
    return registry


def _register_approved_mcp_tools(
    registry: ToolRegistry, *, settings: Settings | None = None
) -> None:
    """Project approved MCP bindings into the single existing ToolRegistry."""

    runtime_settings = settings or get_settings()

    if not getattr(runtime_settings, "mcp_enabled", True):
        return
    try:
        from sqlalchemy import select

        from app.db.models import MCPServer, MCPTool, MCPToolBinding
        from app.mcp.adapter import mcp_tool_adapter_handler
        from app.mcp.mapping import MCPToolDefinitionMapper
        from app.mcp.registry import _session_factory

        with _session_factory()() as db:
            rows = db.execute(
                select(MCPServer, MCPTool)
                .join(MCPTool, MCPTool.server_id == MCPServer.id)
                .join(MCPToolBinding, MCPToolBinding.mcp_tool_id == MCPTool.id)
                .where(
                    MCPServer.enabled.is_(True),
                    MCPTool.enabled.is_(True),
                    MCPTool.review_status == "approved",
                    MCPToolBinding.enabled.is_(True),
                    MCPToolBinding.schema_fingerprint == MCPTool.schema_fingerprint,
                )
            ).all()
            mapper = MCPToolDefinitionMapper()
            for server, tool in rows:
                definition = mapper.map(server, tool)
                registry.register(definition, mcp_tool_adapter_handler, AnyToolInput)
    except Exception as exc:
        # Internal tools remain available, while MCP remains fail-closed when
        # its registry database is unavailable.
        logger.warning("mcp_registry_unavailable tools_not_loaded error=%s", type(exc).__name__)
