from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.response import success
from app.core.security import get_current_user
from app.db.models import SystemSetting
from app.mcp.registry import _session_factory

router = APIRouter()

DEFAULTS: dict[str, Any] = {
    "task_status_bar_enabled": True,
    "autosave_interval_seconds": 30,
    "dangerous_confirmation_mode": "mandatory",
}


class SystemSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(min_length=1, max_length=16)


def _validate_values(values: dict[str, Any]) -> dict[str, Any]:
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unsupported system setting: {sorted(unknown)[0]}")
    normalized = dict(values)
    if "task_status_bar_enabled" in normalized and not isinstance(
        normalized["task_status_bar_enabled"], bool
    ):
        raise ValueError("task_status_bar_enabled must be boolean")
    if "autosave_interval_seconds" in normalized:
        interval = normalized["autosave_interval_seconds"]
        if not isinstance(interval, int) or not 5 <= interval <= 3600:
            raise ValueError("autosave_interval_seconds must be between 5 and 3600")
    if "dangerous_confirmation_mode" in normalized and normalized[
        "dangerous_confirmation_mode"
    ] not in {"mandatory", "policy"}:
        raise ValueError("dangerous_confirmation_mode must be mandatory or policy")
    return normalized


@router.get("", summary="Get non-secret system settings")
async def get_system_settings(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    scope_id = str(user["id"])
    values = dict(DEFAULTS)
    with _session_factory()() as db:
        rows = db.scalars(
            select(SystemSetting).where(
                SystemSetting.scope_type == "user", SystemSetting.scope_id == scope_id
            )
        )
        for row in rows:
            if row.key in values:
                values[row.key] = row.value_json
    return success(request, {"values": values, "scope": "user", "sensitive_fields": []})


@router.patch("", summary="Update non-secret system settings")
async def patch_system_settings(
    payload: SystemSettingsPatch,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    try:
        values = _validate_values(payload.values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    now = datetime.now(UTC)
    scope_id = str(user["id"])
    with _session_factory()() as db:
        for key, value in values.items():
            row = db.scalar(
                select(SystemSetting).where(
                    SystemSetting.scope_type == "user",
                    SystemSetting.scope_id == scope_id,
                    SystemSetting.key == key,
                )
            )
            if row is None:
                row = SystemSetting(
                    id=f"setting_{uuid4().hex[:24]}",
                    scope_type="user",
                    scope_id=scope_id,
                    key=key,
                    updated_by=scope_id,
                    updated_at=now,
                )
                db.add(row)
            row.value_json = value
            row.updated_by = scope_id
            row.updated_at = now
        db.commit()
    return success(
        request,
        {"values": values, "scope": "user", "sensitive_fields": []},
        "system settings updated",
    )
