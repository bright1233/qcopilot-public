from collections.abc import Iterable

from app.agent.router.route_schema import CopilotMode, RouteResult


def _contains_any(message: str, words: Iterable[str]) -> bool:
    return any(word in message for word in words)


def _manual_intent(mode: CopilotMode) -> str:
    return {
        "chat": "general_chat",
        "query": "data_query",
        "rag": "knowledge_rag",
        "workflow": "workflow",
        "report": "report",
        "mcp": "mcp",
        "auto": "general_chat",
    }[mode]


def fallback_route(message: str, mode: CopilotMode = "auto") -> RouteResult:
    text = message.strip().lower()
    if mode != "auto":
        intent = _manual_intent(mode)
        return RouteResult(
            intent=intent,
            confidence=1.0,
            is_complex=mode == "workflow",
            requires_planning=mode == "workflow",
            candidate_capabilities=[intent],
            reason_summary=f"已按用户选择的{mode}模式执行。",
        )

    has_rag = _contains_any(
        text,
        ["知识库", "根据报告", "项目报告", "结合报告", "根据资料", "资料", "文献", "检索"],
    )
    has_query = _contains_any(
        text, ["查询", "筛选", "多少个", "哪些图层", "概率", "钻孔", "数量", "样品"]
    )
    has_workflow = _contains_any(
        text,
        [
            "缓冲",
            "裁剪",
            "叠加",
            "空间分析",
            "分析流程",
            "工作流",
            "规划",
            "地质建模",
            "地层建模",
            "二维地质",
            "坡度",
            "地形分析",
            "异常提取",
        ],
    )
    has_report = _contains_any(
        text, ["生成报告", "找矿预测报告", "储量报告", "报告任务", "准备报告", "形成报告"]
    )
    has_mcp = _contains_any(text, ["mcp", "qgis", "外部工具"])
    has_project_context = _contains_any(
        text,
        ["当前项目", "项目是什么", "项目名称", "项目目的", "项目做什么", "已加载", "数据资产"],
    )
    is_project_asset_question = _contains_any(
        text,
        ["矢量数据文件", "矢量文件", "栅格数据文件", "数据文件有哪些", "文件有哪些"],
    )
    has_data_operation = _contains_any(
        text,
        [
            "查询",
            "筛选",
            "统计",
            "分布",
            "空间",
            "属性",
            "返回",
            "隐患点",
            "道路",
            "水系",
            "地震",
            "钻孔",
        ],
    )
    # Project metadata questions must not be hijacked by the generic
    # data-query keyword "数量".  They are answered from Project/DataAsset
    # context and do not require a layer/entity clarification.
    is_project_context_question = (
        has_project_context
        and not has_data_operation
        and not has_rag
        and not has_workflow
        and not has_report
        and not has_mcp
    )
    signals = [has_rag, has_query, has_workflow, has_report, has_mcp]

    if _contains_any(text, ["帮我分析一下", "分析一下这个"]) and len(text) < 20:
        return RouteResult(
            intent="general_chat",
            confidence=0.35,
            is_complex=False,
            requires_planning=False,
            candidate_capabilities=["general_chat"],
            reason_summary="当前目标缺少图层、文件或上下文，需要进一步明确。",
            needs_user_clarification=True,
            clarification_question="请指定需要分析的图层、文件或结果。",
        )

    if is_project_context_question or (
        is_project_asset_question
        and not has_rag
        and not has_workflow
        and not has_report
        and not has_mcp
    ):
        intent, capabilities = "general_chat", ["general_chat"]
    elif sum(signals) >= 2:
        intent = "mixed"
        capabilities = [
            value
            for active, value in [
                (has_query, "data_query"),
                (has_workflow, "workflow"),
                (has_rag, "knowledge_rag"),
                (has_report, "report"),
                (has_mcp, "mcp"),
            ]
            if active
        ]
    elif has_rag:
        intent, capabilities = "knowledge_rag", ["knowledge_rag"]
    elif has_workflow:
        intent, capabilities = "workflow", ["workflow"]
    elif has_query:
        intent, capabilities = "data_query", ["data_query"]
    elif has_report:
        intent, capabilities = "report", ["report"]
    elif has_mcp:
        intent, capabilities = "mcp", ["mcp"]
    else:
        intent, capabilities = "general_chat", ["general_chat"]

    is_complex = (
        False
        if is_project_context_question
        else (
            intent == "mixed"
            or has_workflow
            or _contains_any(text, ["然后", "再", "并且", "同时", "先", "步骤", "并", "后"])
        )
    )
    return RouteResult(
        intent=intent,
        confidence=0.92 if capabilities != ["general_chat"] else 0.72,
        is_complex=is_complex,
        requires_planning=is_complex,
        candidate_capabilities=capabilities,
        reason_summary=(
            "任务包含多个能力，需要规划后执行。" if is_complex else f"根据任务内容识别为{intent}。"
        ),
    )
