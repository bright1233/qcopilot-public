"""Real RabbitMQ/Celery Mission concurrency matrix at 5/10/20."""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.plan import MissionPlan, MissionStep  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.mission.specialized import AgentToolCall  # noqa: E402
from app.mission.supervisor import MissionSupervisor  # noqa: E402
from app.mission.worker import MissionWorker  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402


def _plan() -> MissionPlan:
    return MissionPlan(
        mission_goal="并发查询真实项目数据",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询真实 Au 数据",
                allowed_tools=["data.query"],
                output_contract={"type": "data_evidence"},
                evidence_policy={"required_refs": ["data_query"]},
                budget={"max_tool_calls": 1},
            )
        ],
        budget={"max_tool_calls": 1, "max_delegations": 1},
    )


def main() -> None:
    repository = MissionRepository(settings.database_url)
    registry = build_default_registry()
    supervisor = MissionSupervisor(repository, registry, AgentRegistry.default())
    worker = MissionWorker()
    worker.check_worker()
    results: dict[str, dict] = {}
    for size in (5, 10, 20):
        pairs = []
        for _index in range(size):
            tag = uuid4().hex[:12]
            mission_id = f"mission_stage9_concurrency_{size}_{tag}"
            run_id = f"mission_run_stage9_concurrency_{size}_{tag}"
            supervisor.submit(_plan(), mission_id=mission_id, run_id=run_id)
            pairs.append((mission_id, run_id))

        def enqueue(pair: tuple[str, str], batch_size: int = size) -> tuple[str, str]:
            _mission_id, run_id = pair
            calls_by_step = {
                "data": [
                    AgentToolCall(
                        tool_id="data.query",
                        params={
                            "message": "查询Au大于100ppb的化探点",
                            "data_source_id": "stage4-postgis-local",
                        },
                    ).model_dump(mode="json")
                ]
            }
            context = {
                "user_id": "user_admin",
                "project_id": "project_001",
                "task_id": f"concurrency_{batch_size}_{run_id}",
            }
            permission_snapshot = {
                "user_id": "user_admin",
                "project_id": "project_001",
                "allowed_tool_ids": ["data.query"],
            }
            task = celery_app.send_task(
                "qcopilot.mission.schedule",
                kwargs={
                    "run_id": run_id,
                    "calls_by_step": calls_by_step,
                    "context": context,
                    "permission_snapshot": permission_snapshot,
                    "input_refs_by_step": {},
                },
                queue=settings.celery_default_queue,
            )
            task_id = str(task.id)
            return run_id, task_id

        # Publishing is intentionally bounded and sequential; the actual
        # Mission executions overlap in the real Celery thread pool below.
        task_pairs = [enqueue(pair) for pair in pairs]
        deadline = time.time() + 180
        while time.time() < deadline:
            statuses = [repository.get_run_snapshot(run_id)["run"]["status"] for _, run_id in pairs]
            if all(status in {"completed", "failed", "cancelled"} for status in statuses):
                break
            time.sleep(1)
        snapshots = [repository.get_run_snapshot(run_id) for _, run_id in pairs]
        if not all(item and item["run"]["status"] == "completed" for item in snapshots):
            raise RuntimeError(f"concurrency {size} failed: {statuses}")
        event_isolation = all(
            len(repository.list_events(run_id)) >= 3 for _, run_id in pairs
        )
        if not event_isolation or len({task_id for _, task_id in task_pairs}) != size:
            raise RuntimeError(f"concurrency isolation failed at {size}")
        results[str(size)] = {
            "requested": size,
            "completed": len(snapshots),
            "unique_task_ids": len({task_id for _, task_id in task_pairs}),
            "event_isolation": event_isolation,
        }
    evidence = {
        "status": "REAL_ENV_PASS",
        "transport": "RabbitMQ",
        "executor": "Celery platform-default queue threads",
        "matrix": results,
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = Path("runtime/stage9/evidence/stage9-concurrency-e2e.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
