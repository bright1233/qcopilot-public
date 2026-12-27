from __future__ import annotations

from app.core.config import settings
from app.reporting.api_service import ReportAgentService


def test_report_export_listing_reads_persisted_artifacts() -> None:
    result = ReportAgentService(settings.stage4_database_url).list_exports()

    assert result["page"] == 1
    assert result["page_size"] == 20
    assert result["total"] >= len(result["items"])
    for item in result["items"]:
        assert item["artifact_id"]
        assert item["run_id"]
        assert item["format"] in {"docx", "pdf"}
        assert item["status"]
