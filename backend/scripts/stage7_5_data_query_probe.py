"""Run deterministic real data-query checks against the Compose Stage 7.5 source."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from run_windows import load_env_file  # noqa: E402

PROJECT_ID = "project_001"
SOURCE_ID = "stage75_postgis"
CASES = (
    ("查询所有矿床", "deposits"),
    ("查询Au含量大于100ppb的化探样品", "geochem_samples"),
    ("查询成矿概率大于0.6的区域", "prediction_zones"),
    ("查询Au大于100ppb的化探点", "geochem_samples"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    args = parser.parse_args()
    load_env_file(args.env_file)

    from app.data_query.engine import DataQueryEngine, DataQueryRequest  # noqa: PLC0415

    engine = DataQueryEngine()
    output: dict[str, Any] = {
        "status": "passed",
        "project_id": PROJECT_ID,
        "data_source_id": SOURCE_ID,
        "cases": [],
    }
    for message, expected_table in CASES:
        request = DataQueryRequest(
            message=message,
            project_id=PROJECT_ID,
            task_id="stage7_5_data_query_probe",
            data_source_id=SOURCE_ID,
            permissions=[f"project:{PROJECT_ID}"],
        )
        prepared = engine.prepare(request)
        if prepared.get("status") != "ready":
            raise RuntimeError(f"{message}: planning failed: {prepared}")
        plan = prepared["plan"]
        if plan.get("base_table") != expected_table:
            raise RuntimeError(
                f"{message}: expected {expected_table}, got {plan.get('base_table')}"
            )
        result = engine.run(request)
        if result.get("status") != "completed":
            raise RuntimeError(f"{message}: execution failed: {result}")
        output["cases"].append(
            {
                "message": message,
                "base_table": plan.get("base_table"),
                "result_id": result.get("result_id"),
                "total_returned": result.get("total_returned"),
                "query_plan_present": bool(result.get("query_plan")),
                "referenced_tables": prepared["sql"].get("referenced_tables", []),
            }
        )
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
