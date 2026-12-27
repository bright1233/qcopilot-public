from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app.operator_skills.registry import OperatorRegistry, operator_registry
from app.operator_skills.schemas import OperatorExecutionRequest
from app.operator_skills.service import OperatorSkillService, operator_skill_service
from app.workflow.schemas import LayerDescriptor


def _handler(operator_id: str, service: OperatorSkillService) -> Callable[..., Any]:
    async def invoke(
        project_id: str,
        parameters: dict[str, Any],
        selected_layers: list[dict[str, Any]],
        confirmed: bool = False,
    ) -> dict[str, Any]:
        request = OperatorExecutionRequest(
            project_id=project_id,
            parameters=parameters,
            selected_layers=[LayerDescriptor.model_validate(item) for item in selected_layers],
            mode="workflow",
            confirmed=confirmed,
        )
        return await service.execute_operator(operator_id, request, user_id="mcp-client")

    return invoke


def create_operator_mcp_server(
    service: OperatorSkillService | None = None,
    registry: OperatorRegistry | None = None,
) -> FastMCP:
    service = service or operator_skill_service
    registry = registry or operator_registry
    server = FastMCP(
        "QCopilot Domain Operators",
        instructions=(
            "地质建模与空间分析算子服务。所有调用必须携带 project_id，"
            "参数由算子 JSON Schema 校验，高风险执行需要 confirmed=true。"
        ),
        host=os.getenv("QCOPILOT_OPERATOR_MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("QCOPILOT_OPERATOR_MCP_PORT", "8010")),
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
    )
    for definition in registry.list():
        server.add_tool(
            _handler(definition.id, service),
            name=definition.mcp_name,
            title=definition.display_name,
            description=(
                f"{definition.description}\n"
                f"参数 Schema：{definition.input_schema}\n"
                f"调用约束：{definition.constraints.model_dump(mode='json')}"
            ),
            annotations=ToolAnnotations(
                title=definition.display_name,
                readOnlyHint=False,
                destructiveHint=False,
                idempotentHint=False,
                openWorldHint=False,
            ),
            meta={
                "qcopilot/operatorId": definition.id,
                "qcopilot/category": definition.category,
                "qcopilot/inputSchema": definition.input_schema,
                "qcopilot/outputSchema": definition.output_schema,
                "qcopilot/constraints": definition.constraints.model_dump(mode="json"),
            },
            structured_output=True,
        )
    return server


operator_mcp_server = create_operator_mcp_server()


if __name__ == "__main__":
    transport = os.getenv("QCOPILOT_OPERATOR_MCP_TRANSPORT", "streamable-http")
    operator_mcp_server.run(transport=transport)  # type: ignore[arg-type]
