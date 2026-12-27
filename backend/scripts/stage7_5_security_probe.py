"""Run real cross-project and report permission regression checks."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reporting.api_service import ReportAgentError, ReportAgentService  # noqa: E402
from app.reporting.resolvers import (  # noqa: E402
    DataResolver,
    ExistingFileResolver,
    ProjectContextResolver,
    RAGEvidenceResolver,
    WorkflowArtifactResolver,
)
from app.schemas.reporting import ReportGenerateRequest, ReportPlanRequest  # noqa: E402
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/postgres"
PROJECT_A = "project_001"
PROJECT_B = "project_002"
USER_A = "stage75-user-a"
USER_B = "stage75-user-b"
KB_A = "kb_stage75_project_a"
ARTIFACT_A = "artifact_98cae3085f61491f88bff1761aeea794"
FILE_A = "stage75_project_001_stage75_project_a_hazard"
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = ROOT / "runtime" / "stage75" / "evidence"


async def run() -> dict:
    persistence = WorkflowPersistence(DATABASE_URL)
    context_resolver = ProjectContextResolver(
        database_url=DATABASE_URL,
        workflow_persistence=persistence,
    )
    context_a = context_resolver.resolve(
        PROJECT_A, user_id=USER_A, permissions=[f"project:{PROJECT_A}"]
    )
    context_b_as_a = context_resolver.resolve(
        PROJECT_B, user_id=USER_A, permissions=[f"project:{PROJECT_A}"]
    )
    context_b_as_b = context_resolver.resolve(
        PROJECT_B, user_id=USER_B, permissions=[f"project:{PROJECT_B}"]
    )
    artifact = WorkflowArtifactResolver(
        database_url=DATABASE_URL,
        persistence=persistence,
        artifact_store=ArtifactStore(ROOT / "runtime" / "stage75" / "artifacts"),
    )
    artifact_a_as_a = artifact.resolve(ARTIFACT_A, project_id=PROJECT_A)
    artifact_a_as_b = artifact.resolve(ARTIFACT_A, project_id=PROJECT_B)
    file_a_as_b = ExistingFileResolver().resolve(
        FILE_A,
        project_context=context_b_as_b.context,
    )
    rag_cross = await RAGEvidenceResolver().resolve(
        "边坡稳定性",
        project_id=PROJECT_B,
        user_id=USER_B,
        task_id="stage75-security-rag-cross-project",
        permissions=[f"knowledge_base:{KB_A}"],
        knowledge_base_ids=[KB_A],
    )
    data_b = await DataResolver().resolve(
        "统计化探样品数量",
        project_id=PROJECT_B,
        user_id=USER_B,
        task_id="stage75-security-data-project-b",
        permissions=[f"project:{PROJECT_B}"],
    )
    service = ReportAgentService(database_url=DATABASE_URL)
    plan_denied: dict[str, str]
    try:
        service.plan(
            ReportPlanRequest(
                report_type="project_summary",
                project_id=PROJECT_B,
                user_request="跨项目报告权限测试",
            ),
            user_id=USER_A,
            permissions=[f"project:{PROJECT_A}"],
        )
    except ReportAgentError as exc:
        plan_denied = {"status": exc.status, "code": exc.code, "message": exc.message}
    else:
        plan_denied = {"status": "unexpectedly_allowed"}

    plan_evidence = json.loads(
        (EVIDENCE_ROOT / "stage75-report-slope_stability.json").read_text(encoding="utf-8")
    )["plan"]
    try:
        service.generate(
            ReportGenerateRequest(
                plan_id=plan_evidence["planId"],
                report_id=plan_evidence["reportId"],
                project_id=PROJECT_B,
            )
        )
    except ReportAgentError as exc:
        generate_denied = {"status": exc.status, "code": exc.code, "message": exc.message}
    else:
        generate_denied = {"status": "unexpectedly_allowed"}

    payload = {
        "project_context": {
            "project_a_as_user_a": context_a.status,
            "project_b_as_user_a": context_b_as_a.status,
            "project_b_as_user_b": context_b_as_b.status,
        },
        "workflow_artifact": {
            "project_a_as_user_a": artifact_a_as_a.status,
            "project_a_as_project_b": artifact_a_as_b.status,
        },
        "existing_file": {"project_a_file_as_project_b": file_a_as_b.status},
        "rag": {
            "project_b_with_project_a_kb": {
                "status": rag_cross.status,
                "citation_count": len(rag_cross.citations),
            }
        },
        "data_query": {
            "project_b_status": data_b.status,
            "source_project": data_b.source_ref.permission_context if data_b.source_ref else None,
        },
        "report_api": {
            "plan_cross_project": plan_denied,
            "generate_cross_project": generate_denied,
        },
        "gates": {
            "context_denied": context_b_as_a.status == "forbidden",
            "artifact_denied": artifact_a_as_b.status in {"missing", "forbidden"},
            "file_not_leaked": file_a_as_b.status in {"missing", "forbidden"},
            "rag_not_leaked": rag_cross.status != "resolved" or len(rag_cross.citations) == 0,
            "data_project_scoped": data_b.source_ref is None
            or data_b.source_ref.permission_context == f"project:{PROJECT_B}",
            "plan_denied": plan_denied.get("code") == "project_forbidden",
            "generate_denied": generate_denied.get("code") == "project_forbidden",
        },
    }
    payload["overall"] = all(payload["gates"].values())
    output = EVIDENCE_ROOT / "stage19-security.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), ensure_ascii=True, indent=2))
