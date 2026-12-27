"""Deterministic registries for report semantics and template definitions."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from app.reporting.domain import (
    ReportTemplateDefinition,
    ReportTypeDefinition,
    TemplateSection,
)
from app.reporting.template_parser import DocxTemplateParser


class ReportTypeRegistry:
    def __init__(self, definitions: Iterable[ReportTypeDefinition] = ()) -> None:
        self._definitions: dict[str, ReportTypeDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: ReportTypeDefinition) -> ReportTypeDefinition:
        existing = self._definitions.get(definition.type_id)
        if existing is not None and existing != definition:
            raise ValueError(f"report type already registered: {definition.type_id}")
        self._definitions[definition.type_id] = definition
        return definition

    def get(self, type_id: str) -> ReportTypeDefinition:
        try:
            return self._definitions[type_id]
        except KeyError as exc:
            raise KeyError(f"unknown report type: {type_id}") from exc

    def list(self) -> list[ReportTypeDefinition]:
        return list(self._definitions.values())


class TemplateDefinitionRegistry:
    """Versioned in-process registry used by planning and parser integration.

    Persisted template rows are authoritative once Step 5's resolver is wired;
    this registry still enforces the central immutability rule for a version.
    """

    def __init__(self, definitions: Iterable[ReportTemplateDefinition] = ()) -> None:
        self._definitions: dict[tuple[str, int], ReportTemplateDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: ReportTemplateDefinition) -> ReportTemplateDefinition:
        key = (definition.template_id, definition.version)
        existing = self._definitions.get(key)
        if existing is not None and existing != definition:
            raise ValueError(
                f"template version is immutable: {definition.template_id} v{definition.version}"
            )
        self._definitions[key] = definition
        return definition

    def get(self, template_id: str, version: int | None = None) -> ReportTemplateDefinition:
        if version is not None:
            try:
                return self._definitions[(template_id, version)]
            except KeyError as exc:
                raise KeyError(f"template version not found: {template_id} v{version}") from exc
        versions = [
            definition
            for (registered_id, _), definition in self._definitions.items()
            if registered_id == template_id
        ]
        if not versions:
            raise KeyError(f"template not found: {template_id}")
        return max(versions, key=lambda item: item.version)

    def list(self, report_type: str | None = None) -> list[ReportTemplateDefinition]:
        values = list(self._definitions.values())
        if report_type is not None:
            values = [item for item in values if item.report_type == report_type]
        return sorted(values, key=lambda item: (item.template_id, item.version))


def _slope_sections() -> list[TemplateSection]:
    return [
        TemplateSection(
            section_key="overview",
            title="项目概况",
            level=1,
            order_index=1,
            generation_mode="hybrid",
            required_sources=["project_metadata"],
        ),
        TemplateSection(
            section_key="geology",
            title="地质背景",
            level=1,
            order_index=2,
            generation_mode="generated",
            depends_on=["overview"],
            required_sources=["rag_evidence"],
        ),
        TemplateSection(
            section_key="monitoring",
            title="监测现状",
            level=1,
            order_index=3,
            generation_mode="table_only",
            depends_on=["overview"],
            required_sources=["data_query"],
            required_tables=["monitoring_summary"],
        ),
        TemplateSection(
            section_key="gis_analysis",
            title="GIS 分析",
            level=1,
            order_index=4,
            generation_mode="figure_only",
            depends_on=["overview"],
            required_sources=["workflow_artifact"],
            required_artifacts=["slope_map"],
        ),
        TemplateSection(
            section_key="assessment",
            title="综合评价",
            level=1,
            order_index=5,
            generation_mode="generated",
            depends_on=["geology", "monitoring", "gis_analysis"],
            required_sources=["data_query", "workflow_artifact"],
        ),
        TemplateSection(
            section_key="conclusion",
            title="结论与建议",
            level=1,
            order_index=6,
            generation_mode="generated",
            depends_on=["assessment"],
        ),
        TemplateSection(
            section_key="abstract",
            title="摘要",
            level=1,
            order_index=7,
            generation_mode="generated",
            depends_on=["conclusion"],
        ),
    ]


def _geology_prospectivity_sections() -> list[TemplateSection]:
    """Company report-v3 semantic sections.

    The source analysis describes these as dynamic sections.  The registry
    keeps the stable semantic keys and lets the planner omit or wait on
    sections whose evidence is not available for a project.
    """

    return [
        TemplateSection(
            section_key="introduction",
            title="绪论",
            level=1,
            order_index=1,
            generation_mode="hybrid",
            required_sources=["project_metadata"],
        ),
        TemplateSection(
            section_key="geological_background",
            title="地质背景",
            level=1,
            order_index=2,
            generation_mode="generated",
            depends_on=["introduction"],
            required_sources=["data_query", "rag_evidence"],
        ),
        TemplateSection(
            section_key="typical_deposits",
            title="典型矿床",
            level=1,
            order_index=3,
            generation_mode="generated",
            depends_on=["geological_background"],
            required_sources=["data_query", "rag_evidence"],
        ),
        TemplateSection(
            section_key="metallogenic_rules",
            title="成矿规律与预测模型",
            level=1,
            order_index=4,
            generation_mode="generated",
            depends_on=["geological_background", "typical_deposits"],
            required_sources=["data_query", "rag_evidence", "workflow_artifact"],
        ),
        TemplateSection(
            section_key="prospectivity_assessment",
            title="找矿远景评价",
            level=1,
            order_index=5,
            generation_mode="hybrid",
            depends_on=["metallogenic_rules"],
            required_sources=["data_query", "workflow_artifact"],
        ),
        TemplateSection(
            section_key="conclusion",
            title="结论与建议",
            level=1,
            order_index=6,
            generation_mode="generated",
            depends_on=["prospectivity_assessment"],
            required_sources=["data_query", "workflow_artifact"],
        ),
        TemplateSection(
            section_key="abstract",
            title="摘要",
            level=1,
            order_index=7,
            generation_mode="generated",
            depends_on=["conclusion"],
            required_sources=["data_query"],
        ),
    ]


def build_default_report_type_registry(*, include_company: bool = False) -> ReportTypeRegistry:
    definitions = [
            ReportTypeDefinition(
                type_id="slope_stability",
                name="边坡稳定性分析报告",
                description="基于监测、地质与 GIS 分析结果的边坡稳定性报告。",
                required_sections=[
                    "overview",
                    "geology",
                    "monitoring",
                    "gis_analysis",
                    "assessment",
                    "conclusion",
                ],
                optional_sections=["abstract"],
                required_source_categories=["project_metadata", "data_query", "workflow_artifact"],
                required_validators=["numeric_fact", "artifact_provenance", "cross_section"],
                default_template_id="system_slope_stability",
                source_priority=[
                    "current_structured_data",
                    "current_query_result",
                    "published_workflow_artifact",
                    "historical_report",
                ],
            ),
            ReportTypeDefinition(
                type_id="hidden_hazard_survey",
                name="隐蔽致灾因素普查报告",
                required_sections=["overview", "survey", "hazards", "assessment", "conclusion"],
                required_source_categories=["project_metadata", "data_query", "rag_evidence"],
                required_validators=["numeric_fact", "citation", "cross_section"],
                default_template_id="system_hidden_hazard_survey",
            ),
            ReportTypeDefinition(
                type_id="mine_geology",
                name="矿山地质报告",
                required_sections=["overview", "geology", "orebody", "resources", "conclusion"],
                required_source_categories=["project_metadata", "data_query", "rag_evidence"],
                required_validators=["numeric_fact", "citation"],
                default_template_id="system_mine_geology",
            ),
            ReportTypeDefinition(
                type_id="exploration_report",
                name="勘查报告",
                required_sections=[
                    "overview",
                    "work",
                    "geology",
                    "exploration_results",
                    "conclusion",
                ],
                required_source_categories=["project_metadata", "data_query", "rag_evidence"],
                required_validators=["numeric_fact", "citation", "cross_section"],
                default_template_id="system_exploration_report",
            ),
            ReportTypeDefinition(
                type_id="monitoring_report",
                name="监测报告",
                required_sections=["overview", "monitoring", "trend", "warning", "conclusion"],
                required_source_categories=["project_metadata", "data_query"],
                required_validators=["numeric_fact", "cross_section"],
                default_template_id="system_monitoring_report",
            ),
            ReportTypeDefinition(
                type_id="project_summary",
                name="项目综合技术报告",
                required_sections=["overview", "data_summary", "analysis", "conclusion"],
                required_source_categories=["project_metadata", "data_query", "rag_evidence"],
                required_validators=["numeric_fact", "citation", "cross_section"],
                default_template_id="system_project_summary",
            ),
            ReportTypeDefinition(
                type_id="custom",
                name="自定义报告",
                description="由项目模板定义章节和来源要求的报告。",
                required_validators=["numeric_fact", "citation", "artifact_provenance"],
            ),
        ]
    if include_company:
        definitions.append(
            ReportTypeDefinition(
                type_id="geology_prospectivity",
                name="地质找矿资源潜力预测研究报告",
                description="根据地矿字典、空间分析工作流和知识库证据生成的找矿预测报告。",
                required_sections=[
                    "introduction",
                    "geological_background",
                    "typical_deposits",
                    "metallogenic_rules",
                    "prospectivity_assessment",
                    "conclusion",
                ],
                optional_sections=["abstract"],
                required_source_categories=[
                    "project_metadata",
                    "data_query",
                    "rag_evidence",
                    "workflow_artifact",
                ],
                required_validators=[
                    "numeric_fact",
                    "citation",
                    "artifact_provenance",
                    "cross_section",
                ],
                default_template_id="system_geology_prospectivity_v3",
                source_priority=[
                    "current_structured_data",
                    "current_query_result",
                    "published_workflow_artifact",
                    "company_domain_dictionary",
                    "historical_report",
                ],
            )
        )
    return ReportTypeRegistry(definitions)


def build_default_template_definition_registry(
    *, include_company: bool = False
) -> TemplateDefinitionRegistry:
    seed_root = Path(__file__).parent / "seed_templates"
    parser = DocxTemplateParser()
    definitions = [
            ReportTemplateDefinition(
                template_id="system_slope_stability",
                version=1,
                report_type="slope_stability",
                title_schema={"prefix": "边坡稳定性分析报告", "date_format": "%Y年%m月%d日"},
                section_schema=_slope_sections(),
                numbering_schema={"heading": "decimal", "figure": "chapter", "table": "chapter"},
            ),
            parser.parse_file(
                seed_root / "hidden_hazard_survey_v1.docx",
                template_id="system_hidden_hazard_survey",
                version=1,
                report_type="hidden_hazard_survey",
            ),
            parser.parse_file(
                seed_root / "project_summary_v1.docx",
                template_id="system_project_summary",
                version=1,
                report_type="project_summary",
            ),
        ]
    if include_company:
        definitions.append(
            ReportTemplateDefinition(
                template_id="system_geology_prospectivity_v3",
                version=3,
                report_type="geology_prospectivity",
                title_schema={
                    "prefix": "地质找矿资源潜力预测研究报告",
                    "date_format": "%Y年%m月%d日",
                    "source": "company_materials/report-template-v3-analysis",
                },
                section_schema=_geology_prospectivity_sections(),
                style_schema={
                    "output": "html_inline_css_to_docx",
                    "chinese_font": "宋体",
                    "english_font": "Times New Roman",
                },
                numbering_schema={"heading": "decimal", "figure": "chapter", "table": "chapter"},
            )
        )
    return TemplateDefinitionRegistry(definitions)


report_type_registry = build_default_report_type_registry()
template_definition_registry = build_default_template_definition_registry()
