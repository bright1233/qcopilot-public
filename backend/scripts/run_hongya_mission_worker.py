"""Run a real Hongya Mission through PostgreSQL, RabbitMQ and the platform queue."""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.data_query.results import QueryResultStore
from app.mission.agents import AgentRegistry
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor
from app.mission.worker import MissionWorker
from app.tools.registry import build_default_registry

PROJECT_ID = "project_hongya_geohazard"
SOURCE_ID = "source_hongya_postgis"
EVIDENCE_FILE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "sichuan_hongya_geohazard_closure"
    / "metadata"
    / "hongya_mission_run.json"
)


def main() -> None:
    mission_id = f"mission_hongya_{uuid4().hex[:16]}"
    run_id = f"mission_run_hongya_{uuid4().hex[:16]}"
    plan = MissionPlan(
        mission_goal="基于洪雅县真实 PostGIS 数据完成地质灾害隐患点统计",
        project_id=PROJECT_ID,
        steps=[
            MissionStep(
                step_id="hazard_count",
                step_type="data",
                agent_id="data_agent",
                goal="统计洪雅县地质灾害隐患点数量",
                allowed_tools=["data.query"],
                output_contract={"type": "data_evidence"},
                evidence_policy={"required_refs": ["data_query"]},
                budget={"max_tool_calls": 1},
            )
        ],
        budget={"max_tool_calls": 1},
    )
    repository = MissionRepository(settings.database_url)
    supervisor = MissionSupervisor(
        repository,
        build_default_registry(),
        AgentRegistry.default(),
    )
    supervisor.submit(plan, mission_id=mission_id, run_id=run_id)
    task_id = MissionWorker().enqueue(
        run_id,
        calls_by_step={
            "hazard_count": [
                AgentToolCall(
                    tool_id="data.query",
                    params={
                        "message": "统计洪雅县地质灾害隐患点数量",
                        "project_id": PROJECT_ID,
                        "data_source_id": SOURCE_ID,
                    },
                ).model_dump(mode="json")
            ]
        },
        context={
            "user_id": "user_admin",
            "project_id": PROJECT_ID,
            "conversation_id": f"conversation_{run_id}",
            "task_id": f"mission_context_{run_id}",
            "permissions": ["data.read"],
        },
        permission_snapshot={
            "project_id": PROJECT_ID,
            "allowed_tool_ids": ["data.query"],
            "permissions": ["data.read"],
        },
    )
    deadline = time.time() + 90
    snapshot = repository.get_run_snapshot(run_id)
    while time.time() < deadline:
        snapshot = repository.get_run_snapshot(run_id)
        if snapshot and snapshot["run"]["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(1)
    if not snapshot or snapshot["run"]["status"] != "completed":
        raise RuntimeError(f"Hongya Mission Worker did not complete: {snapshot}")

    output = snapshot["steps"]["hazard_count"]["output"]
    result_text = json.dumps(output, ensure_ascii=False)
    if "data_query:result_" not in result_text:
        raise RuntimeError(f"real data evidence ref missing: {output}")
    result_id = str(output["evidence_refs"][0]).split(":", 1)[1]
    query_result = QueryResultStore(settings.stage4_database_url).get(
        result_id, project_id=PROJECT_ID
    )
    if query_result is None or not query_result.rows_json:
        raise RuntimeError(f"persisted query result missing: {result_id}")
    hazard_count = int(query_result.rows_json[0].get("count", -1))
    if hazard_count != 249:
        raise RuntimeError(f"unexpected Hongya hazard count: {hazard_count}")
    events = repository.list_events(run_id)
    audit = repository.list_audit_events(run_id)
    evidence = {
        "status": "REAL_ENV_PASS",
        "runtime": "PostgreSQL + RabbitMQ + Celery platform default queue",
        "http_api_authentication": "BLOCKED_ADMIN_CREDENTIAL",
        "mission_id": mission_id,
        "run_id": run_id,
        "celery_task_id": task_id,
        "project_id": PROJECT_ID,
        "data_source_id": SOURCE_ID,
        "tool": "data.query",
        "result": output,
        "query_result": {
            "result_id": result_id,
            "row_count": query_result.row_count,
            "rows": query_result.rows_json,
            "database": "postgres",
            "schema": settings.stage4_schema_name,
        },
        "event_count": len(events),
        "event_types": [item["event_type"] for item in events],
        "audit_count": len(audit),
        "created_at": datetime.now(UTC).isoformat(),
    }
    EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_FILE.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
