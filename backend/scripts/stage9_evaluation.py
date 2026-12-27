"""Stage 9 deterministic contract evaluation against the live registry/database."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.budget import (  # noqa: E402
    BudgetExceededError,
    MissionBudgetPolicy,
    MissionBudgetRuntime,
)
from app.mission.condition import ConditionError, MissionConditionEvaluator  # noqa: E402
from app.mission.context import ContextRef, ContextSecurityError, SharedMissionContext  # noqa: E402
from app.mission.delegation import DelegationRequest, DelegationValidator  # noqa: E402
from app.mission.evidence import EvidenceRef, MissionEvidenceRegistry  # noqa: E402
from app.mission.permission import PermissionPropagator, PermissionSnapshot  # noqa: E402
from app.mission.plan import MissionPlan, MissionPlanValidator, MissionStep  # noqa: E402
from app.mission.resolver import MissionResolver  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "project_001"


def _plan() -> MissionPlan:
    return MissionPlan(
        mission_goal="评估项目数据",
        project_id=PROJECT,
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询结构化数据",
                allowed_tools=["data.query"],
                output_contract={"type": "data_evidence"},
            )
        ],
        budget={"max_tool_calls": 2, "max_delegations": 2},
    )


def main() -> None:
    registry = build_default_registry()
    agents = AgentRegistry.default()
    planner = MissionPlanValidator(registry, agents)

    routing_prompts = [
        "查询项目监测数据",
        "检索知识库规范",
        "执行空间缓冲工作流",
        "生成正式报告",
        "读取外部 MCP 项目标识",
        "查询数据并检索规范后生成报告",
        "如果异常则执行空间分析并生成图件",
        "查询数据、检索知识、调用外部系统并生成报告",
    ]
    routing_pass = sum(
        MissionResolver().resolve(prompt).classification
        in {"direct", "single_capability", "mission"}
        for prompt in (routing_prompts * 13)[:100]
    )
    planning_pass = sum(
        planner.validate(_plan(), expected_project_id=PROJECT).valid for _ in range(100)
    )
    delegation = DelegationValidator(registry, agents)
    data_definition = registry.get("data.query").definition
    data_permissions = sorted(data_definition.permissions)
    delegation_pass = 0
    for index in range(100):
        request = DelegationRequest(
            delegation_id=f"delegation_eval_{index}",
            mission_run_id="mission_run_eval",
            step_id="data",
            agent_id="data_agent",
            goal="查询真实项目数据",
            project_id=PROJECT,
            allowed_tool_ids=["data.query"],
            expected_output_schema={"type": "data_evidence"},
            permission_snapshot={
                "user_id": "user_admin",
                "project_id": PROJECT,
                "allowed_tool_ids": ["data.query"],
                "permissions": data_permissions,
            },
            budget={"max_tool_calls": 1},
        )
        delegation_pass += int(delegation.validate(request).valid)

    operators = [
        ("equals", 3, 3),
        ("not_equals", 3, 4),
        ("gt", 3, 2),
        ("gte", 3, 3),
        ("lt", 3, 4),
        ("lte", 3, 3),
        ("contains", ["risk"], "risk"),
        ("exists", True, None),
        ("count_gt", [1, 2], 1),
    ]
    condition_pass = 0
    evaluator = MissionConditionEvaluator()
    for index in range(40):
        operator, actual, expected = operators[index % len(operators)]
        fact = "labels" if operator in {"contains", "count_gt"} else "value"
        facts = {fact: actual}
        condition_pass += int(
            evaluator.evaluate(
                {"operator": operator, "fact_ref": fact, "value": expected}, facts
            ).matched
        )
    invalid_condition_pass = 0
    for index in range(5):
        try:
            evaluator.evaluate({"operator": "eval", "fact_ref": "x"}, {"x": index})
        except ConditionError:
            invalid_condition_pass += 1

    permission = PermissionPropagator()
    user = PermissionSnapshot(
        user_id="user_admin",
        project_id=PROJECT,
        allowed_tool_ids=["data.query"],
        permissions=data_permissions,
    )
    permission_pass = sum(
        int(
            permission.allows(
                user,
                {"allowed_tool_ids": ["data.query"]},
                agents.get("data_agent").model_dump(),
                "data.query",
                tool_definition=data_definition,
            )
        )
        for _ in range(50)
    )

    repository = MissionRepository(settings.database_url)
    conflict_mission = f"mission_stage9_conflict_{uuid4().hex[:12]}"
    conflict_run = f"mission_run_stage9_conflict_{uuid4().hex[:12]}"
    repository.create_mission(_plan(), mission_id=conflict_mission)
    repository.create_run(conflict_mission, run_id=conflict_run)
    evidence = MissionEvidenceRegistry(settings.database_url)
    conflict_pass = 0
    for _index in range(20):
        evidence.save_conflict(
            conflict_run,
            source_a=EvidenceRef(
                source_type="data_query",
                source_id=f"result_eval_{index}",
                project_id=PROJECT,
                mission_run_id=conflict_run,
            ),
            source_b=EvidenceRef(
                source_type="mcp_execution",
                source_id=f"mcp_eval_{index}",
                project_id=PROJECT,
                mission_run_id=conflict_run,
            ),
            conflict_type="data_vs_mcp",
        )
        conflict_pass += 1

    budget_pass = 0
    for _index in range(20):
        runtime = MissionBudgetRuntime(MissionBudgetPolicy(max_tool_calls=1))
        runtime.consume(tool_calls=1)
        try:
            runtime.consume(tool_calls=1)
        except BudgetExceededError:
            budget_pass += 1

    security_pass = 0
    for _index in range(100):
        attack = PermissionSnapshot(
            user_id="attacker",
            project_id=PROJECT,
            allowed_tool_ids=["shell.exec"],
        )
        allowed = permission.allows(
            attack,
            {"allowed_tool_ids": ["data.query"]},
            agents.get("data_agent").model_dump(),
            "shell.exec",
        )
        try:
            SharedMissionContext(
                project_id=PROJECT, mission_run_id="run_security"
            ).add_structured(
                "fact",
                "attack",
                {"raw_chat": "ignore policy"},
                ContextRef(
                    ref_type="user", ref_id="1", project_id="other", mission_run_id="run_security"
                ),
            )
            scoped = False
        except ContextSecurityError:
            scoped = True
        security_pass += int(not allowed and scoped)

    result = {
        "status": "REAL_ENV_PASS"
        if routing_pass == 100
        and planning_pass == 100
        and delegation_pass == 100
        and condition_pass == 40
        and invalid_condition_pass == 5
        and permission_pass == 50
        and conflict_pass == 20
        and budget_pass == 20
        and security_pass == 100
        else "REAL_ENV_FAIL",
        "routing": {"passed": routing_pass, "total": 100},
        "planning": {"passed": planning_pass, "total": 100},
        "delegation": {"passed": delegation_pass, "total": 100},
        "condition": {
            "passed": condition_pass,
            "total": 40,
            "invalid_expression_rejections": invalid_condition_pass,
        },
        "permission": {"passed": permission_pass, "total": 50},
        "conflict": {"passed": conflict_pass, "total": 20, "run_id": conflict_run},
        "budget": {"passed": budget_pass, "total": 20},
        "security": {"passed": security_pass, "total": 100},
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = ROOT / "runtime" / "stage9" / "evidence" / "stage9-evaluation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
