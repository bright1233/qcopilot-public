"""Real PostgreSQL/RabbitMQ/Celery Mission Worker smoke for Stage 9 Step 20."""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.mission.agents import AgentRegistry
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor
from app.mission.worker import MissionWorker
from app.tools.registry import build_default_registry


def main() -> None:
    project_id = "project_001"
    mission_id = f"mission_stage9_worker_{uuid4().hex[:12]}"
    run_id = f"mission_run_stage9_worker_{uuid4().hex[:12]}"
    plan = MissionPlan(
        mission_goal="通过 Mission Worker 执行一次真实项目数据查询",
        project_id=project_id,
        steps=[
            MissionStep(
                step_id="real_data",
                step_type="data",
                agent_id="data_agent",
                goal="查询 Au 大于 100ppb 的真实化探数据",
                allowed_tools=["data.query"],
                output_contract={"type": "data_evidence"},
                evidence_policy={"required_refs": ["data_query"]},
                budget={"max_tool_calls": 1},
            )
        ],
        budget={"max_tool_calls": 1},
    )
    registry = build_default_registry()
    repository = MissionRepository(settings.database_url)
    supervisor = MissionSupervisor(repository, registry, AgentRegistry.default())
    supervisor.submit(plan, mission_id=mission_id, run_id=run_id)
    task_id = MissionWorker().enqueue(
        run_id,
        calls_by_step={
            "real_data": [
                AgentToolCall(
                    tool_id="data.query",
                    params={
                        "message": "查询Au大于100ppb的化探点",
                        "data_source_id": "stage4-postgis-local",
                    },
                ).model_dump(mode="json")
            ]
        },
        context={
            "user_id": "stage9-worker-e2e",
            "project_id": project_id,
            "conversation_id": f"conversation_{run_id}",
            "task_id": task_id_placeholder(run_id),
            "permissions": ["data.read"],
        },
        permission_snapshot={
            "project_id": project_id,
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
        raise RuntimeError(f"Mission Worker did not complete: {snapshot}")
    output = snapshot["steps"]["real_data"]["output"]
    if "data_query:result_" not in " ".join(output.get("evidence_refs", [])):
        raise RuntimeError(f"real data evidence ref missing: {output}")
    events = repository.list_events(run_id)
    evidence = {
        "status": "REAL_ENV_PASS",
        "runtime": "PostgreSQL + RabbitMQ + Celery platform default queue",
        "mission_id": mission_id,
        "run_id": run_id,
        "celery_task_id": task_id,
        "project_id": project_id,
        "tool": "data.query",
        "result": output,
        "event_types": [item["event_type"] for item in events],
        "event_sequences": [item["sequence"] for item in events],
        "created_at": datetime.now(UTC).isoformat(),
    }
    output_path = Path("runtime/stage9/evidence/stage9-step20-mission-worker.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


def task_id_placeholder(run_id: str) -> str:
    return f"mission-context-{run_id}"


if __name__ == "__main__":
    main()
