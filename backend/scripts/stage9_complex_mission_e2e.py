"""Real cross-runtime Mission E2E for Stage 9.

This composes live PostgreSQL records and real Tool contracts.  The Mission
Worker is the only scheduler; data/RAG/GIS/MCP/Report remain their existing
runtime boundaries.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.db.models import ReportRun as ReportRunRow  # noqa: E402
from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.plan import MissionPlan, MissionStep  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.mission.specialized import AgentToolCall  # noqa: E402
from app.mission.supervisor import MissionSupervisor  # noqa: E402
from app.mission.worker import MissionWorker  # noqa: E402
from app.reporting.runtime import PostgresReportRuntimeRepository  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

PROJECT_ID = "project_001"
DATABASE_URL = settings.database_url


def main() -> None:
    repository = MissionRepository(DATABASE_URL)
    registry = build_default_registry()
    agent_registry = AgentRegistry.default()
    mode = os.getenv("STAGE9_COMPLEX_MODE", "slope")
    is_hidden = mode == "hidden_hazard"
    is_conditional = mode == "conditional"
    mission_id = f"mission_stage9_{mode}_{uuid4().hex[:12]}"
    run_id = f"mission_run_stage9_{mode}_{uuid4().hex[:12]}"

    workflow_persistence = WorkflowPersistence(DATABASE_URL)
    workflow_candidates = [
        item
        for item in workflow_persistence.list_run_snapshots(PROJECT_ID)
        if item["run"]["status"] == "completed"
        and set(item["run"]["output_artifacts_json"] or {})
        >= {"vector_buffer", "slope_raster"}
    ]
    if not workflow_candidates:
        raise RuntimeError("real Stage 7.5 workflow artifact source is unavailable")
    previous_workflow = workflow_candidates[-1]
    workflow_definition = previous_workflow["definition"]
    previous_outputs = previous_workflow["run"]["output_artifacts_json"]
    input_values: dict[str, Any] = {}
    selected_layers = [
        {
            "id": "stage75_faults",
            "project_id": PROJECT_ID,
            "name": "Stage 7.5 faults",
            "layer_type": "vector",
            "geometry_type": "Polygon",
            "crs": previous_outputs["vector_buffer"].get("crs"),
            "format": "geojson",
            "storage_uri": previous_outputs["vector_buffer"].get("storage_uri"),
            "bbox": previous_outputs["vector_buffer"].get("bbox"),
            "feature_count": previous_outputs["vector_buffer"].get("metadata", {}).get(
                "feature_count"
            ),
        },
        {
            "id": "stage75_dem",
            "project_id": PROJECT_ID,
            "name": "Stage 7.5 DEM",
            "layer_type": "raster",
            "crs": previous_outputs["slope_raster"].get("crs"),
            "format": "tif",
            "storage_uri": previous_outputs["slope_raster"].get("storage_uri"),
            "bbox": previous_outputs["slope_raster"].get("bbox"),
            "raster": {
                key: previous_outputs["slope_raster"].get("metadata", {}).get(key)
                for key in (
                    "width",
                    "height",
                    "band_count",
                    "dtype",
                    "nodata",
                    "resolution_x",
                    "resolution_y",
                    "crs",
                    "transform",
                    "bbox",
                )
            },
        },
    ]
    report_runtime = PostgresReportRuntimeRepository(DATABASE_URL)
    with report_runtime.session_factory() as db:
        report_rows = db.scalars(
            select(ReportRunRow)
            .where(
                ReportRunRow.project_id == PROJECT_ID,
                ReportRunRow.status == "completed",
            )
            .order_by(ReportRunRow.created_at.desc())
        ).all()
    report_type = "hidden_hazard_survey" if is_hidden else "slope_stability"
    report_row = next(
        (
            row
            for row in report_rows
            if (row.input_snapshot_json or {}).get("plan", {}).get("report_type")
            == report_type
        ),
        None,
    )
    report_source = report_runtime.get_run(report_row.id) if report_row else None
    if report_source is None or report_source.status != "completed":
        raise RuntimeError("real completed Report source run is unavailable")
    packages = report_source.input_snapshot.get("packages", {})
    mcp_tool = next(
        (
            item
            for item in registry.list(enabled_only=True)
            if item.name.startswith("mcp.stage8_http_readonly.lookup_project_external_id")
        ),
        None,
    )
    if mcp_tool is None:
        raise RuntimeError("approved readonly MCP Tool is unavailable in the live registry")

    plan = MissionPlan(
        mission_goal=(
            "隐蔽致灾因素综合排查并生成可追溯 DOCX 报告"
            if is_hidden
            else (
                "查询异常监测点后按条件生成边坡风险 DOCX 报告"
                if is_conditional
                else "边坡稳定性跨域综合评估并生成可追溯 DOCX 报告"
            )
        ),
        project_id=PROJECT_ID,
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询真实项目 Au 异常化探数据",
                allowed_tools=["data.query"],
                output_contract={"type": "data_evidence"},
                evidence_policy={"required_refs": ["data_query"]},
                budget={"max_tool_calls": 2 if is_hidden else 1},
            ),
            MissionStep(
                step_id="knowledge",
                step_type="knowledge",
                agent_id="knowledge_agent",
                goal="检索真实知识库边坡稳定性证据",
                dependencies=["data"],
                allowed_tools=["rag.search"],
                output_contract={"type": "citation_evidence"},
                evidence_policy={"required_refs": ["rag_citation"]},
                budget={"max_tool_calls": 3 if is_hidden else 1},
            ),
            MissionStep(
                step_id="mcp",
                step_type="mcp",
                agent_id="mcp_agent",
                goal="读取已审核外部项目标识",
                dependencies=["data"],
                allowed_tools=[mcp_tool.name],
                output_contract={"type": "mcp_evidence"},
                evidence_policy={"required_refs": ["mcp_execution"]},
                budget={"max_tool_calls": 1},
            ),
            MissionStep(
                step_id="gis",
                step_type="gis",
                agent_id="gis_agent",
                goal="通过现有 Workflow Runtime 生成真实空间分析 Artifact",
                dependencies=["data"],
                allowed_tools=["workflow.execute"],
                output_contract={"type": "workflow_artifact"},
                evidence_policy={"artifacts": ["workflow_run"]},
                budget={"max_tool_calls": 1, "timeout_seconds": 180},
                confirmation_policy={"required": True},
                condition=(
                    {"operator": "gt", "fact_ref": "data.row_count", "value": 0}
                    if is_conditional
                    else None
                ),
            ),
            MissionStep(
                step_id="report_plan",
                step_type="report",
                agent_id="report_agent",
                goal="基于真实数据、RAG 与 Workflow 来源创建受控报告计划",
                dependencies=["knowledge", "mcp", "gis"],
                allowed_tools=["report.plan"],
                output_contract={"type": "report_plan"},
                evidence_policy={"required_refs": []},
                budget={"max_tool_calls": 1},
            ),
            MissionStep(
                step_id="report_generate",
                step_type="report",
                agent_id="report_agent",
                goal="通过真实 Report Worker 生成 DOCX Artifact",
                dependencies=["report_plan"],
                allowed_tools=["report.generate"],
                output_contract={"type": "report_artifact"},
                evidence_policy={"artifacts": ["report_artifact"]},
                budget={"max_tool_calls": 1, "timeout_seconds": 1200},
            ),
            MissionStep(
                step_id="report_export",
                step_type="report",
                agent_id="report_agent",
                goal="导出已完成报告的真实 DOCX Artifact",
                dependencies=["report_generate"],
                allowed_tools=["report.export"],
                output_contract={"type": "report_artifact"},
                evidence_policy={"artifacts": ["report_artifact"]},
                budget={"max_tool_calls": 1},
            ),
        ],
        budget={
            "max_tool_calls": 14 if is_hidden else 10,
            "max_workflow_runs": 2,
            "max_mcp_calls": 2,
            "max_report_runs": 4,
            "max_delegations": 10,
        },
        metadata={"e2e": "complex_real", "source_workflow_run": previous_workflow["run"]["id"]},
    )
    supervisor = MissionSupervisor(repository, registry, agent_registry)
    supervisor.submit(plan, mission_id=mission_id, run_id=run_id)
    permission = {
        "user_id": "user_admin",
        "project_id": PROJECT_ID,
        "allowed_tool_ids": [
            "data.query",
            "rag.search",
            mcp_tool.name,
            "workflow.execute",
            "report.plan",
            "report.generate",
            "report.export",
        ],
    }
    calls = {
        "data": [
            AgentToolCall(
                tool_id="data.query",
                params={
                    "message": "查询Au大于100ppb的化探点",
                    "data_source_id": "stage4-postgis-local",
                },
            )
        ]
        + (
            [
                AgentToolCall(
                    tool_id="data.query",
                    params={
                        "message": "查询Au大于50ppb的化探点",
                        "data_source_id": "stage4-postgis-local",
                    },
                )
            ]
            if is_hidden
            else []
        ),
        "knowledge": [
            AgentToolCall(
                tool_id="rag.search",
                params={
                    "query": "边坡稳定性",
                    "knowledge_base_ids": ["kb_stage75_project_a"],
                    "top_k": 5,
                },
            )
        ]
        + (
            [
                AgentToolCall(
                    tool_id="rag.search",
                    params={
                        "query": "隐蔽致灾因素",
                        "knowledge_base_ids": ["kb_stage75_project_a"],
                        "top_k": 5,
                    },
                ),
                AgentToolCall(
                    tool_id="rag.search",
                    params={
                        "query": "地质灾害排查方法",
                        "knowledge_base_ids": ["kb_stage75_project_a"],
                        "top_k": 5,
                    },
                ),
            ]
            if is_hidden
            else []
        ),
        "mcp": [
            AgentToolCall(
                tool_id=mcp_tool.name,
                params={"project_id": PROJECT_ID},
            )
        ],
        "gis": [
            AgentToolCall(
                tool_id="workflow.execute",
                params={
                    "workflow": workflow_definition.model_dump(mode="json"),
                    "confirmed": True,
                    "selected_layers": selected_layers,
                    "input_values": input_values,
                },
                confirmed=True,
            )
        ],
        "report_plan": [
            AgentToolCall(
                tool_id="report.plan",
                params={
                    "report_type": "hidden_hazard_survey" if is_hidden else "slope_stability",
                    "project_id": PROJECT_ID,
                    "user_request": (
                        "生成隐蔽致灾综合排查报告"
                        if is_hidden
                        else "生成边坡稳定性综合评估报告"
                    ),
                    "available_sources": [
                        "data_query",
                        "rag_evidence",
                        "project_metadata",
                        "workflow_artifact",
                    ],
                    "available_artifacts": ["hazard_map" if is_hidden else "slope_map"],
                    "available_tables": [
                        "hazard_inventory" if is_hidden else "monitoring_summary"
                    ],
                },
            )
        ],
        "report_generate": [
            AgentToolCall(
                tool_id="report.generate",
                params={
                    "plan_id": "$step.report_plan.result.facts.plan_id",
                    "report_id": "$step.report_plan.result.facts.reportId",
                    "project_id": PROJECT_ID,
                    "packages": packages,
                },
            )
        ],
        "report_export": [
            AgentToolCall(
                tool_id="report.export",
                params={
                    "run_id": "$step.report_generate.result.facts.runId",
                    "format": "docx",
                },
            )
        ],
    }
    task_id = MissionWorker().enqueue(
        run_id,
        calls_by_step={
            key: [item.model_dump(mode="json") for item in values] for key, values in calls.items()
        },
        context={
            "user_id": "user_admin",
            "project_id": PROJECT_ID,
            "conversation_id": f"conversation_{run_id}",
            "task_id": f"mission_task_{run_id}",
            "permissions": ["mcp.tool.execute", "knowledge_base:kb_stage75_project_a"],
            "metadata": {"report_database_url": DATABASE_URL},
        },
        permission_snapshot=permission,
    )
    deadline = time.time() + 420
    snapshot = repository.get_run_snapshot(run_id)
    while time.time() < deadline:
        snapshot = repository.get_run_snapshot(run_id)
        if snapshot and snapshot["run"]["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(2)
    if not snapshot or snapshot["run"]["status"] != "completed":
        raise RuntimeError(f"complex Mission did not complete: {snapshot}")
    statuses = {key: value["status"] for key, value in snapshot["steps"].items()}
    evidence = {
        "status": "REAL_ENV_PASS",
        "mode": mode,
        "mission_id": mission_id,
        "run_id": run_id,
        "celery_task_id": task_id,
        "runtime": (
            "Mission Supervisor + platform default queue + data.query + rag.search + "
            "Workflow + MCP + Report"
        ),
        "step_statuses": statuses,
        "outputs": {key: value["output"] for key, value in snapshot["steps"].items()},
        "event_count": len(repository.list_events(run_id)),
        "audit_count": len(repository.list_audit_events(run_id)),
        "created_at": datetime.now(UTC).isoformat(),
    }
    output_path = Path(
        f"runtime/stage9/evidence/stage9-complex-mission-e2e-{mode}-{run_id}.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path = Path("runtime/stage9/evidence/stage9-complex-mission-summary.json")
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        summary = []
    summary.append(
        {
            "status": evidence["status"],
            "mode": mode,
            "mission_id": mission_id,
            "run_id": run_id,
            "report_artifact": evidence["outputs"].get("report_export", {}).get(
                "artifact_refs", []
            ),
        }
    )
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
