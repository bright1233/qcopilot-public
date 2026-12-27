from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, has_project_access
from app.operator_skills.registry import OperatorNotFoundError, operator_registry, skill_registry
from app.operator_skills.schemas import (
    EvaluationCase,
    OperatorExecutionRequest,
    SkillExecutionRequest,
    SkillPlanRequest,
)
from app.operator_skills.service import operator_skill_service

router = APIRouter()


@router.get("/operators", response_model=ApiEnvelope[dict], summary="List domain operators")
async def list_operators(request: Request, category: str | None = None):
    items = operator_registry.list(category=category)
    return success(
        request,
        {
            "items": [item.model_dump(mode="json") for item in items],
            "total": len(items),
            "categories": operator_registry.categories(),
        },
    )


@router.get(
    "/operators/{operator_id:path}",
    response_model=ApiEnvelope[dict],
    summary="Get one domain operator",
)
async def get_operator(operator_id: str, request: Request):
    try:
        definition = operator_registry.get(operator_id)
    except OperatorNotFoundError as exc:
        raise NotFoundError("operator not found", {"operator_id": operator_id}) from exc
    return success(request, definition.model_dump(mode="json"))


@router.post(
    "/operators/{operator_id:path}/execute",
    response_model=ApiEnvelope[dict],
    summary="Execute one reviewed domain operator",
)
async def execute_operator(
    operator_id: str,
    payload: OperatorExecutionRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        result = await operator_skill_service.execute_operator(
            operator_id,
            payload,
            user_id=user["id"],
            permissions=set(user.get("permissions", [])),
        )
    except OperatorNotFoundError as exc:
        raise NotFoundError("operator not found", {"operator_id": operator_id}) from exc
    except PermissionError as exc:
        raise PermissionDeniedError(detail={"reason": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return success(request, result, "operator execution accepted")


@router.get("/skills", response_model=ApiEnvelope[dict], summary="List task-level Skills")
async def list_skills(request: Request):
    items = skill_registry.list()
    return success(
        request,
        {"items": [item.model_dump(mode="json") for item in items], "total": len(items)},
    )


@router.post("/plan", response_model=ApiEnvelope[dict], summary="Plan a domain Skill workflow")
async def plan_skill(
    payload: SkillPlanRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    plan = operator_skill_service.plan(
        payload,
        user_id=user["id"],
        permissions=set(user.get("permissions", [])),
    )
    return success(request, plan.model_dump(mode="json"), "Skill planning completed")


@router.post("/execute", response_model=ApiEnvelope[dict], summary="Execute a confirmed Skill plan")
async def execute_skill(
    payload: SkillExecutionRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_access(user, payload.plan.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.plan.project_id})
    try:
        result = await operator_skill_service.execute(
            payload,
            permissions=set(user.get("permissions", [])),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return success(request, result.model_dump(mode="json"), "Skill execution accepted")


@router.post(
    "/evaluations/run",
    response_model=ApiEnvelope[dict],
    summary="Evaluate Skill recognition and planning",
)
async def evaluate_skills(
    payload: list[EvaluationCase],
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    forbidden = sorted(
        {item.project_id for item in payload if not has_project_access(user, item.project_id)}
    )
    if forbidden:
        raise PermissionDeniedError(detail={"project_ids": forbidden})
    report = operator_skill_service.evaluate(payload)
    return success(request, report.model_dump(mode="json"), "Skill evaluation completed")
