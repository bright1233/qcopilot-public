from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.core.response import success
from app.core.security import get_current_user, require_permission
from app.platform.runs import RunReconciler

router = APIRouter()


class ReconcileRequest(BaseModel):
    dry_run: bool = True


@router.get("", summary="Inspect durable run leases")
async def get_run_governance(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "system.manage")
    return success(request, RunReconciler().snapshot())


@router.post("/reconcile", summary="Reconcile expired durable runs")
async def reconcile_runs(
    payload: ReconcileRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "system.manage")
    result = RunReconciler().reconcile(dry_run=payload.dry_run)
    return success(request, result, "run reconciliation completed")
