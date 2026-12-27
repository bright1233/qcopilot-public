"""Explicit intelligent data-query planning and execution endpoints."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, Field

from app.core.exceptions import PermissionDeniedError
from app.core.response import success
from app.core.security import get_current_user, has_project_read_access
from app.data_query.engine import DataQueryEngine, DataQueryRequest
from app.data_query.plan import DataQueryPlan
from app.data_query.strategy import QueryStrategy

router = APIRouter()


class DataQueryPayload(BaseModel):
    model_config = {"extra": "forbid"}

    message: str = Field(min_length=1, max_length=8000)
    project_id: str = Field(min_length=1, max_length=64)
    data_source_id: str | None = None
    conversation_id: str | None = None
    map_extent: dict[str, Any] | None = None
    selected_layers: list[str] = Field(default_factory=list, max_length=100)
    visible_layers: list[str] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)
    plan_override: DataQueryPlan | None = Field(
        default=None,
        validation_alias=AliasChoices("plan", "plan_override"),
    )
    confirm: bool = False
    confirmed_plan_hash: str | None = Field(
        default=None,
        validation_alias=AliasChoices("confirmed_plan_hash", "plan_hash"),
    )
    strategy: QueryStrategy | None = Field(
        default=None, validation_alias=AliasChoices("strategy", "query_strategy")
    )


def _request(payload: DataQueryPayload, user: dict[str, Any]) -> DataQueryRequest:
    return DataQueryRequest(
        message=payload.message,
        project_id=payload.project_id,
        user_id=str(user.get("id") or ""),
        task_id=f"query_{uuid4().hex[:16]}",
        data_source_id=payload.data_source_id,
        map_extent=payload.map_extent,
        selected_layers=payload.selected_layers,
        visible_layers=payload.visible_layers,
        permissions=list(user.get("permissions", [])),
        metadata={
            **payload.metadata,
            "conversation_id": payload.conversation_id,
            "_actor_user_id": str(user.get("id") or ""),
        },
        confirmed_plan_hash=payload.confirmed_plan_hash,
        plan_override=payload.plan_override,
        strategy=payload.strategy,
    )


def _ensure_project(user: dict[str, Any], project_id: str) -> None:
    if not has_project_read_access(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})


@router.post("/plan", summary="Preview an intelligent data-query plan")
async def preview_data_query(
    payload: DataQueryPayload,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_project(user, payload.project_id)
    result = DataQueryEngine().prepare(_request(payload, user))
    return success(request, result)


@router.post("/execute", summary="Execute a confirmed intelligent data query")
async def execute_data_query(
    payload: DataQueryPayload,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_project(user, payload.project_id)
    engine = DataQueryEngine()
    data_request = _request(payload, user)
    prepared = engine.prepare(data_request)
    if prepared.get("status") != "ready":
        return success(request, prepared)
    if not payload.confirm:
        return success(
            request,
            {
                **prepared,
                "status": "waiting_user",
                "question": "请先确认查询计划，再执行查询。",
                "requires_confirmation": True,
            },
        )
    if not payload.confirmed_plan_hash:
        return success(
            request,
            {
                **prepared,
                "status": "waiting_user",
                "question": "缺少已确认的查询计划标识，请重新预览后执行。",
                "requires_confirmation": True,
            },
        )
    result = engine.run(data_request)
    return success(request, result)


@router.post("/stream", summary="Stream intelligent data-query planning and result events")
async def stream_data_query(
    payload: DataQueryPayload,
    _request_context: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _ensure_project(user, payload.project_id)
    engine = DataQueryEngine()
    data_request = _request(payload, user)

    def events() -> Iterator[str]:
        prepared = engine.prepare(data_request)
        yield f"event: query.plan\ndata: {json.dumps(prepared, ensure_ascii=False)}\n\n"
        if prepared.get("status") != "ready":
            yield f"event: query.waiting_user\ndata: {json.dumps(prepared, ensure_ascii=False)}\n\n"
            return
        if not payload.confirm or not payload.confirmed_plan_hash:
            waiting = {
                **prepared,
                "status": "waiting_user",
                "question": "请先确认查询计划，再执行查询。",
                "requires_confirmation": True,
            }
            yield f"event: query.waiting_user\ndata: {json.dumps(waiting, ensure_ascii=False)}\n\n"
            yield "event: complete\ndata: {\"status\":\"waiting_user\"}\n\n"
            return
        result = engine.run(data_request)
        yield f"event: query.result\ndata: {json.dumps(result, ensure_ascii=False)}\n\n"
        yield "event: complete\ndata: {\"status\":\"completed\"}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
