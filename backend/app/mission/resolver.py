from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.router.route_rules import fallback_route
from app.agent.router.route_schema import RouteResult

MissionClassification = Literal["direct", "single_capability", "mission"]


class MissionResolution(BaseModel):
    classification: MissionClassification
    capabilities: list[str] = Field(default_factory=list)
    capability_count: int = Field(ge=0)
    dependency_depth: int = Field(ge=0)
    expected_duration_seconds: int = Field(ge=0)
    human_gate: bool = False
    conditional_branch: bool = False
    artifact_dependency: bool = False
    cross_system: bool = False
    reason_summary: str = Field(min_length=1, max_length=240)


class MissionResolver:
    """Protect simple requests while identifying genuine cross-capability work."""

    _CAPABILITY_MAP = {
        "data_query": "data.query",
        "knowledge_rag": "rag.search",
        "workflow": "workflow",
        "report": "report",
        "mcp": "mcp",
    }

    def resolve(self, message: str, *, route: RouteResult | None = None) -> MissionResolution:
        normalized = message.strip().lower()
        route_result = route or fallback_route(message)
        capabilities = self._canonical_capabilities(route_result, normalized)
        human_gate = self._contains(
            normalized, ("确认", "审批", "批准", "高风险", "写入", "执行外部", "需要用户")
        )
        conditional_branch = bool(
            re.search(r"(?:如果|若|当|满足|否则|分支|条件).*(?:则|就|时|分支)?", normalized)
        )
        artifact_dependency = self._contains(
            normalized, ("图件", "成果", "产物", "artifact", "附件", "结果图")
        )
        cross_system = "mcp" in capabilities or self._contains(
            normalized, ("外部系统", "外部工具", "第三方系统")
        )
        sequence = self._contains(
            normalized, ("然后", "再", "最后", "先", "接着", "之后", "并且", "同时")
        )
        mission_required = (
            len(capabilities) >= 2
            or conditional_branch
            or human_gate and (cross_system or len(capabilities) >= 1)
            or artifact_dependency and len(capabilities) >= 2
            or sequence and len(capabilities) >= 2
        )
        if mission_required:
            classification: MissionClassification = "mission"
            depth = max(2, len(capabilities))
            duration = 900
            reason = "任务跨越多个能力或包含条件、审批、外部系统与成果依赖，进入 Mission Runtime。"
        elif not capabilities:
            classification = "direct"
            depth = 0
            duration = 60
            reason = "未识别到跨能力依赖，沿用现有直接问答路径。"
        elif len(capabilities) == 1 and capabilities[0] in {"workflow", "report", "mcp"}:
            classification = "single_capability"
            depth = 1
            duration = 300
            reason = "单一专业能力请求，沿用现有受控 Runtime，不升级为 Mission。"
        else:
            classification = "direct"
            depth = 1
            duration = 120
            reason = "单一查询或知识检索请求，沿用现有直接 Tool 路径。"
        return MissionResolution(
            classification=classification,
            capabilities=capabilities,
            capability_count=len(capabilities),
            dependency_depth=depth,
            expected_duration_seconds=duration,
            human_gate=human_gate,
            conditional_branch=conditional_branch,
            artifact_dependency=artifact_dependency,
            cross_system=cross_system,
            reason_summary=reason,
        )

    def _canonical_capabilities(self, route: RouteResult, message: str) -> list[str]:
        values: list[str] = []
        for capability in route.candidate_capabilities:
            canonical = self._CAPABILITY_MAP.get(capability, capability)
            if canonical not in values and canonical in {
                "data.query",
                "rag.search",
                "workflow",
                "report",
                "mcp",
            }:
                values.append(canonical)
        inferred = {
            "data.query": ("查询", "数据", "监测", "样品", "钻孔", "面积"),
            "rag.search": ("知识库", "规范", "标准", "文献", "资料", "知识"),
            "workflow": ("工作流", "缓冲", "裁剪", "叠加", "坡度", "图件", "空间分析"),
            "report": ("报告", "简报", "正式交付"),
            "mcp": ("mcp", "外部", "第三方系统"),
        }
        for capability, words in inferred.items():
            if capability not in values and self._contains(message, words):
                values.append(capability)
        return values

    @staticmethod
    def _contains(message: str, words: tuple[str, ...]) -> bool:
        return any(word in message for word in words)
