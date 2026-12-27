from __future__ import annotations

from uuid import uuid4

from app.core.config import settings
from app.reporting.api_service import ReportAgentService
from app.schemas.reporting import (
    ReportTemplateCreateRequest,
    ReportTemplateUpdateRequest,
)


def test_report_template_registry_is_materialized_in_postgres() -> None:
    service = ReportAgentService(settings.stage4_database_url)

    result = service.list_templates()

    ids = {item["id"] for item in result["items"]}
    assert "system_project_summary" in ids


def test_report_template_crud_and_version_copy_are_persistent() -> None:
    service = ReportAgentService(settings.stage4_database_url)
    suffix = uuid4().hex[:10]
    created_id: str | None = None
    copied_id: str | None = None

    try:
        created = service.create_template(
            ReportTemplateCreateRequest(
                name=f"自动化验收模板 {suffix}",
                reportType="project_summary",
                description="服务端持久化模板验收",
                scopeType="project",
                definition={
                    "template_id": f"template_{suffix}",
                    "version": 1,
                    "report_type": "project_summary",
                    "section_schema": [
                        {
                            "section_key": "overview",
                            "title": "项目概况",
                            "level": 1,
                            "order_index": 0,
                        }
                    ],
                },
            ),
            user_id="user_admin",
        )
        created_id = created["template"]["id"]
        assert created["template"]["currentVersion"] == 1

        updated = service.update_template(
            created_id,
            ReportTemplateUpdateRequest(
                name=f"自动化验收模板 {suffix}（版本2）",
                definition={
                    "template_id": created_id,
                    "version": 2,
                    "report_type": "project_summary",
                    "section_schema": [
                        {
                            "section_key": "overview",
                            "title": "更新后的项目概况",
                            "level": 1,
                            "order_index": 0,
                        },
                        {
                            "section_key": "conclusion",
                            "title": "结论",
                            "level": 1,
                            "order_index": 1,
                        },
                    ],
                },
            ),
            user_id="user_admin",
        )
        assert updated["template"]["currentVersion"] == 2
        assert len(updated["version"]["definition"]["section_schema"]) == 2

        copied = service.copy_template(created_id, user_id="user_admin")
        copied_id = copied["template"]["id"]
        assert copied_id != created_id
        assert copied["template"]["status"] == "draft"
        assert copied["version"]["templateId"] == copied_id
    finally:
        if copied_id:
            service.archive_template(copied_id, user_id="user_admin")
        if created_id:
            service.archive_template(created_id, user_id="user_admin")
