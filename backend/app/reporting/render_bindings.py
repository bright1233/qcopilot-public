"""Controlled placeholder bindings for the final DOCX render."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Literal

from pydantic import Field

from app.reporting.domain import DomainModel, SourceRef, TemplatePlaceholder
from app.reporting.resolvers import ProjectContext
from app.reporting.section_generator import SectionEvidencePackage

BindingStatus = Literal["resolved", "consumed", "waiting_user", "waiting_source"]
BindingResultStatus = Literal["resolved", "waiting_user", "waiting_source"]


class RenderBinding(DomainModel):
    key: str
    status: BindingStatus
    value: str | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
    reason: str = ""


class RenderBindingResult(DomainModel):
    status: BindingResultStatus
    bindings: dict[str, str] = Field(default_factory=dict)
    records: list[RenderBinding] = Field(default_factory=list)
    consumed_keys: list[str] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)


class RenderBindingResolver:
    """Resolve only values represented by project/source evidence packages."""

    def resolve(
        self,
        placeholders: Sequence[TemplatePlaceholder],
        *,
        project_context: ProjectContext | None,
        packages: Mapping[str, SectionEvidencePackage],
        template_section_keys: set[str],
        section_mapping: Mapping[str, str] | None = None,
        report_date: str | None = None,
    ) -> RenderBindingResult:
        normalized_packages = dict(packages)
        records: list[RenderBinding] = []
        bindings: dict[str, str] = {}
        consumed: list[str] = []
        source_refs: list[SourceRef] = []
        seen: set[str] = set()

        for placeholder in placeholders:
            if placeholder.key in seen:
                continue
            seen.add(placeholder.key)
            record = self._resolve_one(
                placeholder,
                project_context=project_context,
                packages=normalized_packages,
                template_section_keys=template_section_keys,
                section_mapping=section_mapping or {},
                report_date=report_date,
            )
            records.append(record)
            if record.status == "resolved" and record.value is not None:
                bindings[record.key] = record.value
            if record.status == "consumed":
                consumed.append(record.key)
            for source_ref in record.source_refs:
                if self._ref_key(source_ref) not in {
                    self._ref_key(item) for item in source_refs
                }:
                    source_refs.append(source_ref)

        if any(item.status == "waiting_user" for item in records):
            status: BindingResultStatus = "waiting_user"
        elif any(item.status == "waiting_source" for item in records):
            status = "waiting_source"
        else:
            status = "resolved"
        return RenderBindingResult(
            status=status,
            bindings=bindings,
            records=records,
            consumed_keys=consumed,
            source_refs=source_refs,
        )

    def _resolve_one(
        self,
        placeholder: TemplatePlaceholder,
        *,
        project_context: ProjectContext | None,
        packages: Mapping[str, SectionEvidencePackage],
        template_section_keys: set[str],
        section_mapping: Mapping[str, str],
        report_date: str | None,
    ) -> RenderBinding:
        key = placeholder.key
        prefix, _, tail = key.partition(".")
        if prefix == "project":
            return self._project_binding(key, tail, project_context)
        if key == "report.date":
            return RenderBinding(
                key=key,
                status="resolved",
                value=report_date or date.today().isoformat(),
                reason="report metadata clock",
            )
        if prefix == "section":
            return self._section_binding(
                key,
                tail.split(".", 1)[0],
                template_section_keys,
                section_mapping,
            )
        if prefix == "data" and tail.startswith("query."):
            return self._data_binding(key, tail.removeprefix("query."), packages)
        if prefix in {"rag", "citation", "evidence"}:
            return self._evidence_binding(key, self._source_key(tail), packages)
        if prefix in {"workflow", "artifact"}:
            return self._artifact_binding(key, self._source_key(tail), packages)
        if prefix == "figure":
            return self._figure_binding(key, tail, packages)
        if prefix == "table":
            return self._table_binding(key, tail, packages)
        if prefix == "manual":
            if any(package.tables for package in packages.values()):
                return RenderBinding(
                    key=key,
                    status="consumed",
                    reason="materialized table replaces template filler cell",
                )
            return RenderBinding(
                key=key,
                status="waiting_user",
                reason="manual input is required",
            )
        return RenderBinding(
            key=key,
            status="waiting_user",
            reason="placeholder key is not registered",
        )

    @staticmethod
    def _project_binding(
        key: str,
        field: str,
        context: ProjectContext | None,
    ) -> RenderBinding:
        if context is None:
            return RenderBinding(
                key=key,
                status="waiting_user",
                reason="project context is missing",
            )
        value: Any = RenderBindingResolver._project_value(context, field)
        if value is None or value == "":
            return RenderBinding(
                key=key,
                status="waiting_user",
                reason=f"project field is missing: {field}",
            )
        return RenderBinding(
            key=key,
            status="resolved",
            value=str(value),
            source_refs=context.source_refs,
            reason="real PostgreSQL project context",
        )

    @staticmethod
    def _section_binding(
        key: str,
        section_key: str,
        section_keys: set[str],
        section_mapping: Mapping[str, str],
    ) -> RenderBinding:
        semantic_key = section_mapping.get(section_key, section_key)
        if semantic_key not in section_keys:
            return RenderBinding(
                key=key,
                status="waiting_user",
                reason=f"template section is not registered: {semantic_key}",
            )
        return RenderBinding(
            key=key,
            status="consumed",
            reason=f"section content is supplied by ReportContentIR: {semantic_key}",
        )

    def _data_binding(
        self,
        key: str,
        field: str,
        packages: Mapping[str, SectionEvidencePackage],
    ) -> RenderBinding:
        matches: list[tuple[Any, SourceRef]] = []
        for package in packages.values():
            for fact in package.project_facts:
                if fact.fact_key == field or self._fact_alias(field) == fact.fact_key:
                    matches.append((fact.value, fact.source_ref))
            for index, result in enumerate(package.query_results):
                value = self._lookup(result, field)
                if value is not None and index < len(package.query_source_refs):
                    matches.append((value, package.query_source_refs[index]))
                if field == "source_version" and index < len(package.query_source_refs):
                    source_version = package.query_source_refs[index].source_version
                    if source_version:
                        matches.append((source_version, package.query_source_refs[index]))
        if not matches:
            return RenderBinding(
                key=key,
                status="waiting_source",
                reason=f"data.query field is missing: {field}",
            )
        values = {str(value) for value, _ in matches}
        refs = [source_ref for _, source_ref in matches]
        if len(values) > 1:
            return RenderBinding(
                key=key,
                status="waiting_source",
                source_refs=refs,
                reason=f"source conflict for data.query field: {field}",
            )
        return RenderBinding(
            key=key,
            status="resolved",
            value=next(iter(values)),
            source_refs=refs,
            reason="real data.query result",
        )

    def _evidence_binding(
        self,
        key: str,
        citation_key: str,
        packages: Mapping[str, SectionEvidencePackage],
    ) -> RenderBinding:
        records = [record for package in packages.values() for record in package.citations]
        records.extend(record for package in packages.values() for record in package.rag_evidence)
        selected = self._select_evidence(citation_key, packages, records)
        if not selected:
            return RenderBinding(
                key=key,
                status="waiting_source",
                reason=f"real citation is missing: {citation_key}",
            )
        if key.startswith("rag.evidence.") or key.startswith("rag.") and ".citation." not in key:
            value = "\n".join(
                str(record.evidence.get("content") or "").strip() for record in selected
            ).strip()
        else:
            value = ", ".join(
                f"[{record.citation_id}] {record.document_title} p.{record.page_start}"
                for record in selected
            )
        return RenderBinding(
            key=key,
            status="resolved",
            value=value,
            source_refs=[record.source_ref for record in selected],
            reason="real Stage 5 citation/evidence",
        )

    def _artifact_binding(
        self,
        key: str,
        artifact_key: str,
        packages: Mapping[str, SectionEvidencePackage],
    ) -> RenderBinding:
        artifacts = [
            artifact
            for package in packages.values()
            for artifact in package.workflow_artifacts
        ]
        artifact = next((item for item in artifacts if item.artifact_id == artifact_key), None)
        if artifact is None and artifact_key in {"risk_zone", "slope_zone", "analysis_result"}:
            artifact = next(
                (
                    item
                    for item in artifacts
                    if item.artifact_type in {"vector", "raster"}
                ),
                None,
            )
        if artifact is None:
            return RenderBinding(
                key=key,
                status="waiting_source",
                reason=f"workflow artifact is missing: {artifact_key}",
            )
        return RenderBinding(
            key=key,
            status="resolved",
            value=artifact.artifact_id,
            source_refs=[artifact.source_ref],
            reason="real Workflow Artifact",
        )

    def _figure_binding(
        self,
        key: str,
        figure_key: str,
        packages: Mapping[str, SectionEvidencePackage],
    ) -> RenderBinding:
        artifacts = [artifact for package in packages.values() for artifact in package.figures]
        artifact = next(
            (
                item
                for item in artifacts
                if item.artifact_id == figure_key
                or str(item.metadata.get("figure_key") or "") == figure_key
            ),
            None,
        )
        if artifact is None:
            return RenderBinding(
                key=key,
                status="waiting_source",
                reason=f"composed figure is missing: {figure_key}",
            )
        return RenderBinding(
            key=key,
            status="consumed",
            source_refs=[artifact.source_ref],
            reason="figure is supplied by controlled Figure Composer output",
        )

    def _table_binding(
        self,
        key: str,
        table_key: str,
        packages: Mapping[str, SectionEvidencePackage],
    ) -> RenderBinding:
        for package in packages.values():
            if any(str(item.get("table_key") or "") == table_key for item in package.tables):
                return RenderBinding(
                    key=key,
                    status="consumed",
                    source_refs=package.table_source_refs,
                    reason="table is supplied by controlled Table Composer output",
                )
        return RenderBinding(
            key=key,
            status="waiting_source",
            reason=f"composed table is missing: {table_key}",
        )

    @staticmethod
    def _lookup(value: Any, path: str) -> Any:
        current = value
        for key in path.split("."):
            if not isinstance(current, dict) or key not in current:
                return None
            current = current[key]
        return current

    @staticmethod
    def _project_value(context: ProjectContext, field: str) -> Any:
        current: Any = context
        for part in field.split("."):
            if isinstance(current, Mapping):
                current = current.get(part)
            else:
                current = getattr(current, part, None)
            if current is None:
                break
        if current is not None:
            return current
        current = context.metadata
        for part in field.split("."):
            if not isinstance(current, Mapping) or part not in current:
                return None
            current = current[part]
        return current

    @staticmethod
    def _fact_alias(field: str) -> str:
        return {
            "monitoring_count": "sample_count",
            "sample_count": "sample_count",
            "fault_total": "fault_count",
        }.get(field, field)

    @staticmethod
    def _select_evidence(
        citation_key: str,
        packages: Mapping[str, SectionEvidencePackage],
        records: Sequence[Any],
    ) -> list[Any]:
        exact = RenderBindingResolver._unique_records(
            record for record in records if record.citation_id == citation_key
        )
        if exact:
            return exact
        aliases = {
            "geology_summary": "geology",
            "geology": "geology",
            "method": "survey",
            "survey": "survey",
            "hazard": "hazards",
        }
        package_key = aliases.get(citation_key, citation_key)
        for key, package in packages.items():
            if key == package_key or key.endswith(f".{package_key}"):
                package_records = [*package.citations, *package.rag_evidence]
                if package_records:
                    return RenderBindingResolver._unique_records(package_records)
        return []

    @staticmethod
    def _unique_records(records: Sequence[Any]) -> list[Any]:
        result: list[Any] = []
        seen: set[str] = set()
        for record in records:
            key = str(record.citation_id)
            if key not in seen:
                result.append(record)
                seen.add(key)
        return result

    @staticmethod
    def _source_key(value: str) -> str:
        for prefix in ("citation.", "evidence.", "artifact."):
            if value.startswith(prefix):
                return value.removeprefix(prefix)
        return value

    @staticmethod
    def _ref_key(source_ref: SourceRef) -> tuple[str, str, str | None]:
        return source_ref.source_type, source_ref.source_id, source_ref.source_version
