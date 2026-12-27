from __future__ import annotations

import pytest

from app.reporting.domain import ReportTemplateDefinition, TemplateSection
from app.reporting.registry import (
    TemplateDefinitionRegistry,
    build_default_report_type_registry,
    build_default_template_definition_registry,
)


def test_default_report_type_registry_keeps_semantics_separate_from_templates() -> None:
    registry = build_default_report_type_registry()
    values = {item.type_id: item for item in registry.list()}
    assert set(values) == {
        "slope_stability",
        "hidden_hazard_survey",
        "mine_geology",
        "exploration_report",
        "monitoring_report",
        "project_summary",
        "custom",
    }
    assert values["slope_stability"].default_template_id == "system_slope_stability"
    assert values["slope_stability"].required_sections


def test_template_registry_resolves_latest_and_filters_by_report_type() -> None:
    registry = build_default_template_definition_registry()
    registry.register(
        ReportTemplateDefinition(
            template_id="template_custom",
            version=1,
            report_type="custom",
            section_schema=[TemplateSection(section_key="a", title="A")],
        )
    )
    registry.register(
        ReportTemplateDefinition(
            template_id="template_custom",
            version=2,
            report_type="custom",
            section_schema=[
                TemplateSection(section_key="a", title="A"),
                TemplateSection(section_key="b", title="B"),
            ],
        )
    )
    assert registry.get("template_custom").version == 2
    assert [item.template_id for item in registry.list("custom")] == [
        "template_custom",
        "template_custom",
    ]


def test_published_template_version_is_immutable() -> None:
    registry = TemplateDefinitionRegistry()
    original = ReportTemplateDefinition(
        template_id="template_immutable",
        version=1,
        report_type="custom",
        section_schema=[TemplateSection(section_key="a", title="A")],
    )
    registry.register(original)
    registry.register(original.model_copy(deep=True))
    with pytest.raises(ValueError, match="immutable"):
        registry.register(
            ReportTemplateDefinition(
                template_id="template_immutable",
                version=1,
                report_type="custom",
                section_schema=[TemplateSection(section_key="a", title="Changed")],
            )
        )
