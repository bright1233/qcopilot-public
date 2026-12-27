"""Section-scoped evidence packages and controlled section generation."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import Field, model_validator

from app.reporting.domain import DomainModel, ReportFact, SourceRef
from app.reporting.planner import MissingRequirement, ReportSectionPlan
from app.reporting.registries import EvidenceRecord, RegisteredArtifact


class SectionEvidencePackage(DomainModel):
    """The minimal, section-scoped input to a section writer."""

    section_key: str = Field(min_length=1)
    template_instruction: str = ""
    project_facts: list[ReportFact] = Field(default_factory=list)
    query_results: list[dict[str, Any]] = Field(default_factory=list)
    query_source_refs: list[SourceRef] = Field(default_factory=list)
    rag_evidence: list[EvidenceRecord] = Field(default_factory=list)
    citations: list[EvidenceRecord] = Field(default_factory=list)
    workflow_artifacts: list[RegisteredArtifact] = Field(default_factory=list)
    figures: list[RegisteredArtifact] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)
    table_source_refs: list[SourceRef] = Field(default_factory=list)
    manual_notes: list[str] = Field(default_factory=list)
    previous_section_summary: str = ""
    missing_requirements: list[MissingRequirement] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_scope_and_sources(self) -> SectionEvidencePackage:
        derived_refs = [
            *(fact.source_ref for fact in self.project_facts),
            *self.query_source_refs,
            *(record.source_ref for record in self.rag_evidence),
            *(record.source_ref for record in self.citations),
            *(artifact.source_ref for artifact in self.workflow_artifacts),
            *(artifact.source_ref for artifact in self.figures),
            *self.table_source_refs,
        ]
        if not self.source_refs:
            object.__setattr__(self, "source_refs", self._unique_refs(derived_refs))
        known = {self._ref_key(item) for item in self.source_refs}
        not_in_snapshot = [item for item in derived_refs if self._ref_key(item) not in known]
        if not_in_snapshot:
            raise ValueError("every package item must be represented by source_refs")
        if len(self.citations) not in {0, len(self.rag_evidence)}:
            raise ValueError("citations must correspond one-to-one with rag_evidence when provided")
        return self

    @staticmethod
    def _ref_key(source_ref: SourceRef) -> tuple[str, str, str | None]:
        return source_ref.source_type, source_ref.source_id, source_ref.source_version

    @classmethod
    def _unique_refs(cls, refs: list[SourceRef]) -> list[SourceRef]:
        result: list[SourceRef] = []
        seen: set[tuple[str, str, str | None]] = set()
        for source_ref in refs:
            key = cls._ref_key(source_ref)
            if key not in seen:
                result.append(source_ref)
                seen.add(key)
        return result


ContentBlockType = Literal[
    "heading",
    "paragraph",
    "bullet_list",
    "numbered_list",
    "figure_ref",
    "table_ref",
    "quote",
    "note",
    "caption",
    "page_break",
]


class ContentBlock(DomainModel):
    block_type: ContentBlockType
    text: str = ""
    style_role: str | None = None
    items: list[str] = Field(default_factory=list)
    ref_key: str | None = None
    claim_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    table_key: str | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReportContentIR(DomainModel):
    """Renderer-neutral section content; it contains no Word style IDs."""

    section_key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    blocks: list[ContentBlock] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    table_keys: list[str] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)


class SectionGenerationResult(DomainModel):
    status: Literal[
        "generated",
        "waiting_source",
        "waiting_user",
        "manual_override",
        "failed",
    ]
    content: ReportContentIR | None = None
    message: str = ""
    error_code: str | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
    quality_report: dict[str, Any] = Field(default_factory=dict)


SectionWriter = Callable[
    [ReportSectionPlan, SectionEvidencePackage],
    ReportContentIR | Awaitable[ReportContentIR],
]


class SectionGenerator:
    """Generate one section from a bounded package, never from project-wide state."""

    def __init__(self, writer: SectionWriter | None = None) -> None:
        self.writer = writer

    async def generate(
        self,
        plan: ReportSectionPlan,
        package: SectionEvidencePackage,
        *,
        existing_content: ReportContentIR | None = None,
        manual_override: bool = False,
    ) -> SectionGenerationResult:
        if package.section_key != plan.section_key:
            return SectionGenerationResult(
                status="failed",
                message="SectionEvidencePackage section_key does not match SectionPlan",
            )
        if manual_override and existing_content is not None:
            return SectionGenerationResult(
                status="manual_override",
                content=existing_content,
                source_refs=existing_content.source_refs,
                message="manual section content preserved",
            )
        if package.missing_requirements:
            status: Literal["waiting_source", "waiting_user"] = (
                "waiting_user"
                if any(item.resolution == "waiting_user" for item in package.missing_requirements)
                else "waiting_source"
            )
            placeholder = ReportContentIR(
                section_key=plan.section_key,
                title=plan.title,
                blocks=[
                    ContentBlock(block_type="heading", text=plan.title),
                    ContentBlock(
                        block_type="note",
                        text="【待补充】"
                        + "；".join(item.message for item in package.missing_requirements),
                        metadata={"placeholder": True},
                    ),
                ],
                missing_requirements=[item.requirement_id for item in package.missing_requirements],
            )
            return SectionGenerationResult(
                status=status,
                content=placeholder,
                message="section evidence package has unresolved requirements",
            )
        try:
            if self.writer is not None:
                candidate = self.writer(plan, package)
                content = await candidate if inspect.isawaitable(candidate) else candidate
            else:
                content = self._deterministic_content(plan, package)
            self._validate_content_sources(content, package)
        except (TypeError, ValueError) as exc:
            return SectionGenerationResult(
                status="failed", message=f"section generation rejected: {exc}"
            )
        return SectionGenerationResult(
            status="generated",
            content=content,
            source_refs=content.source_refs,
        )

    @classmethod
    def _deterministic_content(
        cls, plan: ReportSectionPlan, package: SectionEvidencePackage
    ) -> ReportContentIR:
        blocks = [ContentBlock(block_type="heading", text=plan.title)]
        for fact in package.project_facts:
            if fact.validation.get("internal_only"):
                continue
            value = json.dumps(fact.value, ensure_ascii=False, default=str)
            unit = f" {fact.unit}" if fact.unit else ""
            blocks.append(
                ContentBlock(
                    block_type="paragraph",
                    text=f"{fact.fact_key}：{value}{unit}",
                    fact_ids=[fact.id],
                    source_refs=[fact.source_ref],
                    metadata={"fact_key": fact.fact_key, "value_type": fact.value_type},
                )
            )
        for result, source_ref in zip(
            package.query_results, package.query_source_refs, strict=False
        ):
            result_id = str(result.get("result_id") or source_ref.source_id)
            blocks.append(
                ContentBlock(
                    block_type="paragraph",
                    text=f"结构化查询结果：{result_id}",
                    source_refs=[source_ref],
                    metadata={"result_id": result_id, "query_type": result.get("query_type")},
                )
            )
        for record in package.rag_evidence:
            blocks.append(
                ContentBlock(
                    block_type="quote",
                    text=f"[{record.citation_id}] {record.evidence.get('content', '')}",
                    citation_ids=[record.citation_id],
                    source_refs=[record.source_ref],
                    metadata={"citation_id": record.citation_id, "page_start": record.page_start},
                )
            )
        # Raw Workflow Artifacts (GeoJSON/TIFF) are provenance inputs, not
        # necessarily Word-compatible images.  Only composed figure artifacts
        # enter a figure block; the raw artifacts remain visible as controlled
        # source notes so their provenance is not lost.
        for artifact in package.figures:
            blocks.append(
                ContentBlock(
                    block_type="figure_ref",
                    ref_key=artifact.artifact_id,
                    text=artifact.artifact_type,
                    artifact_ids=[artifact.artifact_id],
                    source_refs=[artifact.source_ref],
                    metadata={"format": artifact.format, "storage_uri": artifact.storage_uri},
                )
            )
        for artifact in package.workflow_artifacts:
            blocks.append(
                ContentBlock(
                    block_type="note",
                    text=f"Workflow Artifact：{artifact.artifact_id}（{artifact.artifact_type}）",
                    artifact_ids=[artifact.artifact_id],
                    source_refs=[artifact.source_ref],
                    metadata={
                        "workflow_artifact_id": artifact.artifact_id,
                        "format": artifact.format,
                        "storage_uri": artifact.storage_uri,
                    },
                )
            )
        for table in package.tables:
            table_key = str(table.get("table_key") or table.get("id") or "")
            refs = [item for item in table.get("source_refs", []) if isinstance(item, SourceRef)]
            blocks.append(
                ContentBlock(
                    block_type="table_ref",
                    ref_key=table_key or None,
                    text=str(table.get("title") or table_key),
                    table_key=table_key or None,
                    source_refs=refs,
                )
            )
        content_claim_ids: list[str] = []
        content_citation_ids: list[str] = []
        content_fact_ids: list[str] = []
        content_artifact_ids: list[str] = []
        content_table_keys: list[str] = []
        for block in blocks:
            for item, target in (
                (block.claim_ids, content_claim_ids),
                (block.citation_ids, content_citation_ids),
                (block.fact_ids, content_fact_ids),
                (block.artifact_ids, content_artifact_ids),
            ):
                for value in item:
                    if value not in target:
                        target.append(value)
            if block.table_key and block.table_key not in content_table_keys:
                content_table_keys.append(block.table_key)
        return ReportContentIR(
            section_key=plan.section_key,
            title=plan.title,
            blocks=blocks,
            claim_ids=content_claim_ids,
            citation_ids=content_citation_ids,
            fact_ids=content_fact_ids,
            artifact_ids=content_artifact_ids,
            table_keys=content_table_keys,
            source_refs=package.source_refs,
        )

    @classmethod
    def _validate_content_sources(
        cls, content: ReportContentIR, package: SectionEvidencePackage
    ) -> None:
        if content.section_key != package.section_key:
            raise ValueError("generated content section_key does not match package")
        package_refs = {cls._ref_key(item) for item in package.source_refs}
        for block in content.blocks:
            for source_ref in block.source_refs:
                if cls._ref_key(source_ref) not in package_refs:
                    raise ValueError(
                        "content block contains a source outside the evidence package: "
                        f"{source_ref.source_id}"
                    )
            if (
                block.block_type in {"paragraph", "quote", "bullet_list", "numbered_list"}
                and not block.source_refs
            ):
                raise ValueError(f"{block.block_type} block has no source reference")
        content.source_refs = cls._unique_refs(
            [source_ref for block in content.blocks for source_ref in block.source_refs]
        )

    @staticmethod
    def _ref_key(source_ref: SourceRef) -> tuple[str, str, str | None]:
        return source_ref.source_type, source_ref.source_id, source_ref.source_version

    @classmethod
    def _unique_refs(cls, refs: list[SourceRef]) -> list[SourceRef]:
        result: list[SourceRef] = []
        seen: set[tuple[str, str, str | None]] = set()
        for source_ref in refs:
            key = cls._ref_key(source_ref)
            if key not in seen:
                result.append(source_ref)
                seen.add(key)
        return result
