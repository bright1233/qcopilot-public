"""Validate Stage 4 PostGIS schema refresh and real read-only data queries."""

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

CASES = (
    ("project_001", "stage4-postgis-local", "查询所有矿床", "deposits"),
    ("project_001", "stage4-postgis-local", "查询Au含量大于100ppb的化探样品", "geochem_samples"),
    ("project_001", "stage4-postgis-local", "查询成矿概率大于0.6的区域", "prediction_zones"),
    (
        "project_hongya_geohazard",
        "source_hongya_postgis",
        "查询洪雅县地质灾害隐患点",
        "hongya_hazard_points",
    ),
    (
        "project_zhaoyuan_gold_targeting",
        "source_zhaoyuan_gold_postgis",
        "查询招远市金矿床",
        "zhaoyuan_gold_deposits",
    ),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=str(BACKEND_ROOT / ".env.local"),
        help="dotenv file loaded before importing the application settings",
    )
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    if Path(args.env_file).is_file():
        load_env_file(args.env_file)

    from app.data_query.catalog import SchemaRegistry  # noqa: PLC0415
    from app.data_query.engine import DataQueryEngine, DataQueryRequest  # noqa: PLC0415

    registry = SchemaRegistry()
    engine = DataQueryEngine()
    output: dict[str, Any] = {"status": "passed", "cases": []}
    for project_id, source_id, message, expected_table in CASES:
        prepared = engine.prepare(
            DataQueryRequest(
                message=message,
                project_id=project_id,
                task_id="stage5_real_data_query_probe",
                data_source_id=source_id,
                permissions=["*"],
            )
        )
        if prepared.get("status") != "ready":
            raise RuntimeError(f"{message}: planning failed: {prepared.get('question')}")
        plan = prepared["plan"]
        if plan.get("base_table") != expected_table:
            raise RuntimeError(
                f"{message}: expected {expected_table}, got {plan.get('base_table')}"
            )
        item: dict[str, Any] = {
            "project_id": project_id,
            "data_source_id": source_id,
            "message": message,
            "base_table": plan.get("base_table"),
            "filter_count": len(plan.get("filters", [])),
            "referenced_tables": prepared["sql"].get("referenced_tables", []),
        }
        if not args.plan_only:
            result = engine.run(
                DataQueryRequest(
                    message=message,
                    project_id=project_id,
                    task_id="stage5_real_data_query_probe",
                    data_source_id=source_id,
                    permissions=["*"],
                )
            )
            if result.get("status") != "completed":
                raise RuntimeError(f"{message}: execution failed: {result}")
            item.update(
                {
                    "result_id": result.get("result_id"),
                    "total_returned": result.get("total_returned"),
                    "query_plan_present": bool(result.get("query_plan")),
                }
            )
        output["cases"].append(item)
    output["schema_sources"] = {
        source_id: len(registry.list_entries(source_id))
        for source_id in {case[1] for case in CASES}
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
