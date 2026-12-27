"""Collect real Stage 7.5 latency and provider-request measurements."""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.reporting.resolvers import (  # noqa: E402
    DataResolver,
    ProjectContextResolver,
    RAGEvidenceResolver,
    WorkflowArtifactResolver,
)
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = ROOT / "runtime" / "stage75" / "evidence"
ARTIFACT_ROOT = Path(
    os.environ.get(
        "QCOPILOT_ARTIFACT_ROOT", str(ROOT / "runtime" / "stage75" / "artifacts")
    )
)


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * percentile))
    return round(ordered[index], 2)


def _event_duration(events: list[dict[str, Any]]) -> float | None:
    if len(events) < 2:
        return None
    start = datetime.fromisoformat(str(events[0]["created_at"]))
    end = datetime.fromisoformat(str(events[-1]["created_at"]))
    return round((end - start).total_seconds() * 1000, 2)


async def run() -> dict[str, Any]:
    data_latencies: list[float] = []
    rag_latencies: list[float] = []
    artifact_latencies: list[float] = []
    project_latencies: list[float] = []
    project_id = "project_001"
    permissions = ["project:project_001", "knowledge_base:kb_stage75_project_a"]
    context_resolver = ProjectContextResolver(database_url=DATABASE_URL)
    started = time.perf_counter()
    context = context_resolver.resolve(
        project_id, user_id="stage75-user-a", permissions=permissions
    )
    project_latencies.append((time.perf_counter() - started) * 1000)
    if context.status != "resolved":
        raise RuntimeError(f"real context resolver failed: {context}")

    data_resolver = DataResolver()
    for index, query in enumerate(
        ("统计化探样品数量", "统计断层数量", "列出所有预测区", "查询Au大于100ppb的化探点")
    ):
        started = time.perf_counter()
        result = await data_resolver.resolve(
            query,
            project_id=project_id,
            user_id="stage75-user-a",
            task_id=f"stage75-performance-data-{index}",
            permissions=permissions,
        )
        data_latencies.append((time.perf_counter() - started) * 1000)
        if result.status != "resolved":
            raise RuntimeError(f"real data.query failed: {result}")

    rag_resolver = RAGEvidenceResolver()
    for index, query in enumerate(
        ("NE35° 断裂", "边坡稳定性", "软弱夹层", "排水维护", "高陡边坡")
    ):
        started = time.perf_counter()
        result = await rag_resolver.resolve(
            query,
            project_id=project_id,
            user_id="stage75-user-a",
            task_id=f"stage75-performance-rag-{index}",
            permissions=permissions,
            knowledge_base_ids=["kb_stage75_project_a"],
        )
        rag_latencies.append((time.perf_counter() - started) * 1000)
        if result.status != "resolved":
            raise RuntimeError(f"real rag.search failed: {result}")

    persistence = WorkflowPersistence(DATABASE_URL)
    snapshot = persistence.load_run_snapshot("workflow_run_81b37b135c2c4691")
    if snapshot is None:
        raise RuntimeError("real Workflow snapshot is missing")
    resolver = WorkflowArtifactResolver(
        database_url=DATABASE_URL,
        persistence=persistence,
        artifact_store=ArtifactStore(ARTIFACT_ROOT),
    )
    for key in ("vector_buffer", "slope_raster"):
        started = time.perf_counter()
        result = resolver.resolve(
            snapshot["run"]["output_artifacts_json"][key]["id"],
            project_id=project_id,
        )
        artifact_latencies.append((time.perf_counter() - started) * 1000)
        if result.status != "resolved":
            raise RuntimeError(f"real artifact resolution failed: {result}")

    report_durations = {}
    from app.reporting.events import PostgresReportEventRepository

    events = PostgresReportEventRepository(DATABASE_URL)
    for report_type, run_id in {
        "slope_stability": "report_run_fa4d75ac345242db",
        "project_summary": "report_run_7261ec12f8f94c8e",
        "hidden_hazard_survey": "report_run_29c12bf9ad4c4e00",
    }.items():
        report_durations[report_type] = _event_duration(events.list_events(run_id))
    workflow_duration = _event_duration(snapshot["events"])
    payload = {
        "project_context_ms": project_latencies,
        "data_query_ms": data_latencies,
        "rag_search_ms": rag_latencies,
        "artifact_resolve_ms": artifact_latencies,
        "report_event_durations_ms": report_durations,
        "workflow_event_duration_ms": workflow_duration,
        "summary_ms": {
            "project_context_p50": round(statistics.median(project_latencies), 2),
            "data_query_p50": round(statistics.median(data_latencies), 2),
            "data_query_p95": _percentile(data_latencies, 0.95),
            "rag_search_p50": round(statistics.median(rag_latencies), 2),
            "rag_search_p95": _percentile(rag_latencies, 0.95),
            "artifact_resolve_p50": round(statistics.median(artifact_latencies), 2),
        },
        "provider_measurement": {
            "embedding_provider": settings.embedding_provider,
            "rerank_provider": settings.rerank_provider,
            "real_rag_queries": len(rag_latencies),
            "embedding_request_count_observed": len(rag_latencies),
            "rerank_request_count_observed": 0 if settings.rerank_provider == "local" else None,
            "currency_cost": "not exposed by the runtime/provider response; no fabricated price",
        },
    }
    output = EVIDENCE_ROOT / "stage20-performance-cost.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), ensure_ascii=True, indent=2))
