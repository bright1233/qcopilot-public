"""Aggregate only fresh real Stage 9.5 smoke artifacts into one matrix."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.artifacts import ArtifactStore

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    audit = _load(EVIDENCE / "stage95-current-readiness-audit.json")
    workflow = _load(ROOT / "runtime" / "stage75" / "evidence" / "stage10-workflow.json")
    qgis = _load(EVIDENCE / "stage95-qgis-worker-smoke.json")
    reports = {
        report_type: _load(
            ROOT / "runtime" / "stage75" / "evidence" / f"stage75-report-{report_type}.json"
        )
        for report_type in ("slope_stability", "project_summary", "hidden_hazard_survey")
    }
    mcp = _load(EVIDENCE / "stage95-mcp-smoke.json")
    shared_rate_limit = _load(EVIDENCE / "stage95-shared-rate-limit.json")
    mission_dirs = (
        ROOT / "backend" / "runtime" / "stage9" / "evidence",
        ROOT / "runtime" / "stage9" / "evidence",
    )
    missions = sorted(
        [
            item
            for mission_dir in mission_dirs
            for item in mission_dir.glob("stage9-complex-mission-e2e-*.json")
        ],
        key=lambda item: item.stat().st_mtime,
    )
    mission = _load(missions[-1]) if missions else {}
    store = ArtifactStore(
        Path(
            os.environ.get(
                "QCOPILOT_ARTIFACT_ROOT", str(ROOT / "runtime" / "stage75" / "artifacts")
            )
        )
    )
    workflow_files = []
    for item in (workflow.get("outputs") or {}).values():
        artifact_id = item.get("id")
        path = store.path_for_external(artifact_id) if artifact_id else None
        workflow_files.append(
            {
                "artifact_id": artifact_id,
                "exists": bool(path and path.exists()),
                "size_bytes": path.stat().st_size if path and path.exists() else 0,
            }
        )
    report_cases = []
    for report_type, value in reports.items():
        docx = value.get("docx") or {}
        inspection = value.get("docx_inspection") or {}
        report_cases.append(
            {
                "report_type": report_type,
                "status": docx.get("status"),
                "artifact_id": docx.get("artifactId"),
                "exists": inspection.get("exists"),
                "size_bytes": inspection.get("size_bytes", 0),
            }
        )
    checks = [
        {
            "name": "postgresql_postgis",
            "pass": bool(
                audit.get("status") == "REAL_ENV_PASS"
                and audit.get("database", {}).get("spatial_probe")
            ),
        },
        {
            "name": "rabbitmq_celery",
            "pass": len(audit.get("celery", {}).get("ping", [])) >= 5
            and len(audit.get("celery", {}).get("health_tasks", {})) == 5,
        },
        {
            "name": "gis_vector_raster",
            "pass": workflow.get("status") == "completed"
            and all(item["exists"] for item in workflow_files),
        },
        {
            "name": "pyqgis_native_buffer",
            "pass": qgis.get("status") == "REAL_ENV_PASS"
            and qgis.get("provenance", {}).get("tool_name") == "native:buffer",
        },
        {
            "name": "report_docx",
            "pass": len(report_cases) >= 3
            and all(item["status"] == "success" and item["exists"] for item in report_cases),
        },
        {
            "name": "mcp_http",
            "pass": mcp.get("streamable_http", {}).get("unique_remote_tools", 0) >= 100
            and mcp.get("streamable_http", {}).get("fingerprint_match_rate") == 1.0,
        },
        {
            "name": "mcp_stdio",
            "pass": mcp.get("stdio", {}).get("test", {}).get("status") == "healthy",
        },
        {
            "name": "mission_cross_runtime",
            "pass": mission.get("status") == "REAL_ENV_PASS"
            and all(
                value == "completed" for value in (mission.get("step_statuses") or {}).values()
            ),
        },
        {
            "name": "shared_rate_limit",
            "pass": shared_rate_limit.get("status") == "REAL_ENV_PASS"
            and shared_rate_limit.get("redis_shared") is True
            and shared_rate_limit.get("allowed_sequence") == [True, True, True, False],
        },
    ]
    payload = {
        "status": "REAL_ENV_PASS" if all(item["pass"] for item in checks) else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "checks": checks,
        "source_evidence": {
            "readiness": "stage95-current-readiness-audit.json",
            "workflow": "../stage75/evidence/stage10-workflow.json",
            "qgis": "stage95-qgis-worker-smoke.json",
            "reports": sorted(reports),
            "mcp": "stage95-mcp-smoke.json",
            "shared_rate_limit": "stage95-shared-rate-limit.json",
            "mission": str(missions[-1]) if missions else None,
        },
        "workflow_artifacts": workflow_files,
        "report_docx": report_cases,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-capability-smoke.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
