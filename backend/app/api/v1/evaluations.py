from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

from app.core.response import ApiEnvelope, success
from app.schemas.evaluation import EvaluationMetricRead, EvaluationSummaryRead

router = APIRouter()

_METRIC_LABELS = {
    "routing": "路由评测",
    "planning": "规划评测",
    "delegation": "委派评测",
    "condition": "条件评测",
    "permission": "权限评测",
    "conflict": "冲突检测",
    "budget": "预算控制",
    "security": "安全评测",
}


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@router.get(
    "/summary",
    response_model=ApiEnvelope[EvaluationSummaryRead],
    summary="Read persisted evaluation evidence",
)
async def get_evaluation_summary(request: Request):
    root = _project_root()
    stage9_relative = "backend/runtime/stage9/evidence/stage9-evaluation.json"
    stage95_relative = "runtime/stage95/evidence/stage95-final-acceptance.json"
    stage9 = _read_json(root / stage9_relative)
    stage95 = _read_json(root / stage95_relative)
    metrics: list[EvaluationMetricRead] = []
    if stage9:
        for key, label in _METRIC_LABELS.items():
            value = stage9.get(key)
            if not isinstance(value, dict):
                continue
            passed = int(value.get("passed", 0))
            total = int(value.get("total", 0))
            metrics.append(
                EvaluationMetricRead(
                    key=key,
                    label=label,
                    passed=passed,
                    total=total,
                    status=(
                        str(stage9.get("status", "UNKNOWN"))
                        if passed == total and total > 0
                        else "FAILED"
                    ),
                    source_file=stage9_relative,
                )
            )
    runtime_acceptance: dict[str, Any] = {}
    if stage95:
        items = stage95.get("items")
        if isinstance(items, list):
            passed = sum(
                1
                for item in items
                if isinstance(item, dict) and item.get("status") == "REAL_ENV_PASS"
            )
            runtime_acceptance = {
                "status": str(stage95.get("status", "UNKNOWN")),
                "passed": passed,
                "total": len(items),
                "source_file": stage95_relative,
            }
    available_sources = [
        source
        for source, value in ((stage9_relative, stage9), (stage95_relative, stage95))
        if value is not None
    ]
    statuses = [item.status for item in metrics]
    if runtime_acceptance:
        statuses.append(str(runtime_acceptance.get("status", "UNKNOWN")))
    status = (
        "REAL_ENV_PASS"
        if statuses and all(item == "REAL_ENV_PASS" for item in statuses)
        else "UNAVAILABLE"
        if not statuses
        else "FAILED"
    )
    generated_at = stage9.get("created_at") if stage9 else None
    if stage95 and stage95.get("generated_at"):
        generated_at = stage95["generated_at"]
    data = EvaluationSummaryRead(
        status=status,
        generated_at=str(generated_at) if generated_at else None,
        metrics=metrics,
        runtime_acceptance=runtime_acceptance,
        sources=available_sources,
    )
    return success(request, data)
