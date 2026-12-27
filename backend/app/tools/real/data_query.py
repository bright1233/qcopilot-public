from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.data_query.engine import DataQueryEngine, DataQueryRequest
from app.data_query.strategy import QueryStrategy
from app.tools.schemas import ToolContext


class DataQueryInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    message: str = Field(min_length=1)
    data_source_id: str | None = None
    map_extent: dict[str, Any] | None = None
    selected_layers: list[str] = Field(default_factory=list)
    visible_layers: list[str] = Field(default_factory=list)
    confirmed_plan_hash: str | None = None
    strategy: QueryStrategy | None = None


class DataQueryTool:
    def __init__(self, engine: DataQueryEngine | None = None) -> None:
        self.engine = engine or DataQueryEngine()

    def run(self, params: DataQueryInput, context: ToolContext) -> dict[str, Any]:
        request = DataQueryRequest(
            message=params.message,
            project_id=context.project_id,
            user_id=context.user_id,
            task_id=context.task_id,
            data_source_id=params.data_source_id,
            map_extent=params.map_extent,
            selected_layers=params.selected_layers,
            visible_layers=params.visible_layers,
            permissions=context.permissions,
            metadata=context.metadata,
            confirmed_plan_hash=params.confirmed_plan_hash,
            strategy=params.strategy,
        )
        if not context.metadata.get("query_confirmation_required") or params.confirmed_plan_hash:
            return self.engine.run(request)
        prepared = self.engine.prepare(request)
        if prepared.get("status") != "ready":
            return prepared
        return {
            **prepared,
            "status": "waiting_user",
            "question": "请确认查询计划后执行。",
            "requires_confirmation": True,
        }


data_query_tool = DataQueryTool()


async def data_query_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    context.metadata["tool_name"] = "data.query"
    return data_query_tool.run(DataQueryInput.model_validate(params), context)
