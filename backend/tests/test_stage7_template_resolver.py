from __future__ import annotations

from app.reporting.domain import ReportTemplate, ReportTemplateDefinition, ReportTemplateVersion
from app.reporting.registry import build_default_report_type_registry
from app.reporting.template_resolver import TemplateCatalogItem, TemplateResolver


def _item(
    template_id: str,
    *,
    scope: str = "system",
    project_id: str | None = None,
    organization_id: str | None = None,
    version: int = 1,
) -> TemplateCatalogItem:
    template = ReportTemplate(
        id=template_id,
        project_id=project_id,
        organization_id=organization_id,
        name=template_id,
        report_type="slope_stability",
        scope_type=scope,
        current_version=version,
        status="published",
    )
    definition = ReportTemplateDefinition(
        template_id=template_id,
        version=version,
        report_type="slope_stability",
    )
    return TemplateCatalogItem(
        template=template,
        version=ReportTemplateVersion(
            template_id=template_id,
            version=version,
            definition=definition,
            published=True,
        ),
        definition=definition,
    )


def test_explicit_template_has_highest_priority() -> None:
    resolver = TemplateResolver(build_default_report_type_registry())
    resolution = resolver.resolve(
        report_type="slope_stability",
        candidates=[_item("system_slope_stability"), _item("explicit")],
        explicit_template_id="explicit",
    )
    assert resolution.status == "resolved"
    assert resolution.selected is not None
    assert resolution.selected.template.id == "explicit"
    assert resolution.priority == "explicit"


def test_project_template_beats_report_type_default() -> None:
    resolver = TemplateResolver(build_default_report_type_registry())
    resolution = resolver.resolve(
        report_type="slope_stability",
        project_id="project_001",
        candidates=[
            _item("system_slope_stability"),
            _item("project_template", scope="project", project_id="project_001"),
        ],
    )
    assert resolution.status == "resolved"
    assert resolution.selected is not None
    assert resolution.selected.template.id == "project_template"


def test_multiple_same_priority_templates_wait_for_user() -> None:
    resolver = TemplateResolver(build_default_report_type_registry())
    resolution = resolver.resolve(
        report_type="slope_stability",
        project_id="project_001",
        candidates=[
            _item("project_a", scope="project", project_id="project_001"),
            _item("project_b", scope="project", project_id="project_001"),
        ],
    )
    assert resolution.status == "waiting_user"
    assert [item.template.id for item in resolution.candidates] == ["project_a", "project_b"]


def test_missing_template_is_explicit() -> None:
    resolver = TemplateResolver(build_default_report_type_registry())
    resolution = resolver.resolve(
        report_type="slope_stability",
        candidates=[],
        explicit_template_id="missing",
    )
    assert resolution.status == "missing"
    assert resolution.selected is None
