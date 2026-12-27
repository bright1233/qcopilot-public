from __future__ import annotations

from app.core.config import settings
from app.services.storage_summary import StorageSummaryService


def test_storage_summary_reports_measured_real_usage_without_fake_capacity() -> None:
    result = StorageSummaryService(settings.stage4_database_url).summary()

    assert result["used_bytes"] >= 0
    assert result["status"] in {"measured_only", "capacity_configured"}
    assert set(result["measured_components"]) == {
        "data_assets_bytes",
        "knowledge_documents_bytes",
        "workflow_artifacts_bytes",
    }
    if result["capacity_bytes"] is None:
        assert result["usage_percent"] is None
