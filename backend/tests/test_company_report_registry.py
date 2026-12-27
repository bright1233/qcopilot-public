from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)
from app.reporting.template_mapping import TemplateSemanticMapper


def test_company_geology_prospectivity_template_is_available_when_enabled() -> None:
    report_types = build_default_report_type_registry(include_company=True)
    templates = build_default_template_definition_registry(include_company=True)
    report_type = report_types.get("geology_prospectivity")
    template = templates.get("system_geology_prospectivity_v3", 3)
    mapping = TemplateSemanticMapper().map(template, report_type)

    assert mapping.status == "resolved"
    assert template.style_schema["output"] == "html_inline_css_to_docx"
    assert template.section_schema[-1].section_key == "abstract"
