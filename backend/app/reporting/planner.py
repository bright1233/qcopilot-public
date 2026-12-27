"""Structured report planning and dependency-graph construction."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings
from app.reporting.domain import ReportTemplateDefinition, ReportTypeDefinition
from app.reporting.template_mapping import TemplateSemanticMapper


class DataRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    section_key: str
    query_key: str
    description: str = ""


class EvidenceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    section_key: str
    query: str
    description: str = ""


class ArtifactRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    section_key: str
    artifact_key: str
    description: str = ""


class MissingRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_type: Literal[
        "missing_project_field",
        "missing_document_evidence",
        "missing_query_data",
        "missing_workflow_artifact",
        "missing_figure",
        "missing_table",
        "source_conflict",
    ]
    requirement_id: str
    section_key: str
    message: str
    resolution: Literal[
        "waiting_user",
        "waiting_dependency",
        "run_data_query",
        "run_rag_search",
        "run_workflow",
        "placeholder",
    ]


class ReportSectionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_key: str
    title: str
    level: int
    order_index: int
    generation_mode: str
    depends_on: list[str] = Field(default_factory=list)
    required_sources: list[str] = Field(default_factory=list)
    required_artifacts: list[str] = Field(default_factory=list)
    required_tables: list[str] = Field(default_factory=list)


class ReportPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str
    template_id: str
    template_version: int
    title: str
    sections: list[ReportSectionPlan]
    required_queries: list[DataRequirement] = Field(default_factory=list)
    required_evidence: list[EvidenceRequirement] = Field(default_factory=list)
    required_artifacts: list[ArtifactRequirement] = Field(default_factory=list)
    missing_requirements: list[MissingRequirement] = Field(default_factory=list)
    generation_order: list[str] = Field(default_factory=list)
    estimated_outputs: list[str] = Field(default_factory=list)
    # Physical template heading key -> controlled semantic section key.
    # Keeping this mapping in the durable plan lets render and resume use the
    # same interpretation of a template version after a process restart.
    template_section_mapping: dict[str, str] = Field(default_factory=dict)


class SectionDependencyGraph:
    def __init__(self, sections: list[ReportSectionPlan] | None = None) -> None:
        self._dependencies: dict[str, set[str]] = {}
        section_list = sections or []
        keys = {section.section_key for section in section_list}
        if len(keys) != len(section_list):
            raise ValueError("section dependency graph contains duplicate sections")
        for section in section_list:
            dependencies = set(section.depends_on)
            if section.section_key in dependencies:
                raise ValueError(f"section cannot depend on itself: {section.section_key}")
            unknown = dependencies - keys
            if unknown:
                raise ValueError(f"unknown section dependencies: {sorted(unknown)}")
            self._dependencies[section.section_key] = dependencies

    def add(self, section_key: str, depends_on: list[str] | set[str] = ()) -> None:
        if section_key in self._dependencies:
            raise ValueError(f"section already exists: {section_key}")
        dependencies = set(depends_on)
        if section_key in dependencies:
            raise ValueError(f"section cannot depend on itself: {section_key}")
        unknown = dependencies - set(self._dependencies)
        if unknown:
            raise ValueError(f"unknown section dependencies: {sorted(unknown)}")
        self._dependencies[section_key] = dependencies

    def topological_order(self) -> list[str]:
        dependencies = {key: set(value) for key, value in self._dependencies.items()}
        dependents: dict[str, set[str]] = defaultdict(set)
        for section_key, required in dependencies.items():
            for dependency in required:
                dependents[dependency].add(section_key)
        ready = deque(sorted(key for key, value in dependencies.items() if not value))
        ordered: list[str] = []
        while ready:
            current = ready.popleft()
            ordered.append(current)
            for dependent in sorted(dependents[current]):
                dependencies[dependent].discard(current)
                if not dependencies[dependent]:
                    ready.append(dependent)
        if len(ordered) != len(dependencies):
            remaining = sorted(set(dependencies) - set(ordered))
            raise ValueError(f"section dependency graph contains a cycle: {remaining}")
        return ordered

    def dependents_of(self, section_key: str) -> set[str]:
        if section_key not in self._dependencies:
            raise KeyError(section_key)
        result: set[str] = set()
        pending = [section_key]
        while pending:
            current = pending.pop()
            for candidate, dependencies in self._dependencies.items():
                if current in dependencies and candidate not in result:
                    result.add(candidate)
                    pending.append(candidate)
        return result


class ReportPlanner:
    def __init__(self, *, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def plan(
        self,
        *,
        user_request: str,
        report_type: ReportTypeDefinition,
        template: ReportTemplateDefinition,
        project_name: str | None = None,
        available_source_categories: set[str] | None = None,
        available_artifacts: set[str] | None = None,
        available_tables: set[str] | None = None,
    ) -> ReportPlan:
        source_categories = available_source_categories or set()
        artifacts = available_artifacts or set()
        tables = available_tables or set()
        mapping = TemplateSemanticMapper().map(template, report_type)
        if mapping.status != "resolved":
            raise ValueError(mapping.reason or "template semantic mapping requires review")
        physical_to_semantic = {
            binding.source_section_key: str(binding.semantic_section_key)
            for binding in mapping.bindings
            if binding.status == "mapped" and binding.semantic_section_key
        }
        sections = [
            ReportSectionPlan(
                section_key=physical_to_semantic[section.section_key],
                title=self._display_title(section.title),
                level=section.level,
                order_index=section.order_index,
                generation_mode=section.generation_mode,
                depends_on=[physical_to_semantic[item] for item in section.depends_on],
                required_sources=section.required_sources,
                required_artifacts=section.required_artifacts,
                required_tables=section.required_tables,
            )
            for section in template.section_schema
        ]
        graph = self._build_graph(sections)
        required_queries: list[DataRequirement] = []
        required_evidence: list[EvidenceRequirement] = []
        required_artifacts: list[ArtifactRequirement] = []
        missing: list[MissingRequirement] = []
        for section in sections:
            for source in section.required_sources:
                requirement_id = f"{section.section_key}:{source}"
                if source == "data_query":
                    required_queries.append(
                        DataRequirement(
                            requirement_id=requirement_id,
                            section_key=section.section_key,
                            query_key=section.section_key,
                            description=f"resolve structured data for {section.title}",
                        )
                    )
                    if source not in source_categories:
                        missing.append(
                            MissingRequirement(
                                requirement_type="missing_query_data",
                                requirement_id=requirement_id,
                                section_key=section.section_key,
                                message=f"{section.title} requires data.query",
                                resolution="run_data_query",
                            )
                        )
                elif source == "rag_evidence":
                    required_evidence.append(
                        EvidenceRequirement(
                            requirement_id=requirement_id,
                            section_key=section.section_key,
                            query=section.title,
                            description=f"resolve Stage 5 evidence for {section.title}",
                        )
                    )
                    if source not in source_categories:
                        missing.append(
                            MissingRequirement(
                                requirement_type="missing_document_evidence",
                                requirement_id=requirement_id,
                                section_key=section.section_key,
                                message=f"{section.title} requires verified RAG evidence",
                                resolution="run_rag_search",
                            )
                        )
                elif source == "project_metadata" and source not in source_categories:
                    missing.append(
                        MissingRequirement(
                            requirement_type="missing_project_field",
                            requirement_id=requirement_id,
                            section_key=section.section_key,
                            message=f"{section.title} requires project metadata",
                            resolution="waiting_user",
                        )
                    )
                elif source == "workflow_artifact" and source not in source_categories:
                    missing.append(
                        MissingRequirement(
                            requirement_type="missing_workflow_artifact",
                            requirement_id=requirement_id,
                            section_key=section.section_key,
                            message=f"{section.title} requires an existing Workflow Artifact",
                            resolution="waiting_dependency",
                        )
                    )
            for artifact_key in section.required_artifacts:
                requirement_id = f"{section.section_key}:{artifact_key}"
                required_artifacts.append(
                    ArtifactRequirement(
                        requirement_id=requirement_id,
                        section_key=section.section_key,
                        artifact_key=artifact_key,
                        description=f"resolve artifact {artifact_key}",
                    )
                )
                if artifact_key not in artifacts:
                    missing.append(
                        MissingRequirement(
                            requirement_type="missing_figure",
                            requirement_id=requirement_id,
                            section_key=section.section_key,
                            message=f"required figure/artifact is missing: {artifact_key}",
                            resolution="run_workflow",
                        )
                    )
            for table_key in section.required_tables:
                if table_key not in tables:
                    missing.append(
                        MissingRequirement(
                            requirement_type="missing_table",
                            requirement_id=f"{section.section_key}:{table_key}",
                            section_key=section.section_key,
                            message=f"required table is missing: {table_key}",
                            resolution="run_data_query",
                        )
                    )

        title_prefix = str(
            template.title_schema.get("prefix")
            or template.title_schema.get("title")
            or ""
        )
        title = title_prefix
        if project_name:
            title = f"{title_prefix} - {project_name}" if title_prefix else project_name
        if not title:
            title = user_request.strip() or "未命名报告"
        estimated_outputs = [
            "docx",
            *[f"figure:{key}" for key in sorted(artifacts)],
            *[f"table:{key}" for key in sorted(tables)],
        ]
        if self.settings.report_pdf_enabled:
            estimated_outputs.insert(1, "pdf")
        return ReportPlan(
            report_type=report_type.type_id,
            template_id=template.template_id,
            template_version=template.version,
            title=title,
            sections=sections,
            required_queries=required_queries,
            required_evidence=required_evidence,
            required_artifacts=required_artifacts,
            missing_requirements=missing,
            generation_order=graph.topological_order(),
            estimated_outputs=estimated_outputs,
            template_section_mapping=physical_to_semantic,
        )

    @staticmethod
    def _display_title(title: str) -> str:
        """Remove source numbering so the assembler owns numbering once."""

        import re

        return re.sub(
            r"^\s*(?:\d+\.)*\d+\s*[、.．:：\-—]*\s*",
            "",
            title or "",
        ).strip()

    @staticmethod
    def _build_graph(sections: list[ReportSectionPlan]) -> SectionDependencyGraph:
        keys = {section.section_key for section in sections}
        graph = SectionDependencyGraph()
        for section in sections:
            unknown = set(section.depends_on) - keys
            if unknown:
                raise ValueError(
                    "section "
                    f"{section.section_key} references unknown dependencies: {sorted(unknown)}"
                )
            graph._dependencies[section.section_key] = set(section.depends_on)
        return graph
