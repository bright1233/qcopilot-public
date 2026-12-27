"""Section and cross-section validation gates before formal rendering."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Literal

from pydantic import Field

from app.reporting.claims import NumericFactValidator, NumericValidationResult
from app.reporting.domain import DomainModel, ReportClaim, ReportFact
from app.reporting.planner import ReportSectionPlan
from app.reporting.registries import FactRegistry
from app.reporting.section_generator import ReportContentIR, SectionEvidencePackage
from app.reporting.validators import (
    ArtifactProvenanceValidationResult,
    CitationValidationResult,
)


class ValidationIssue(DomainModel):
    code: str
    message: str
    severity: Literal["error", "warning"] = "error"


SectionValidationStatus = Literal[
    "passed",
    "repair",
    "waiting_source",
    "waiting_user",
    "failed_validation",
]


class SectionValidationResult(DomainModel):
    status: SectionValidationStatus
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class SectionReview(DomainModel):
    section_key: str
    content: ReportContentIR
    claims: list[ReportClaim] = Field(default_factory=list)
    facts: list[ReportFact] = Field(default_factory=list)


class CrossSectionValidationResult(DomainModel):
    status: Literal["passed", "source_conflict", "failed_validation"]
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class SectionValidator:
    """Apply all section gates and stop formal generation on invalid output."""

    def validate(
        self,
        plan: ReportSectionPlan,
        package: SectionEvidencePackage,
        content: ReportContentIR,
        *,
        numeric_validation: NumericValidationResult | None = None,
        citation_validation: CitationValidationResult | None = None,
        artifact_validation: ArtifactProvenanceValidationResult | None = None,
    ) -> SectionValidationResult:
        issues: list[ValidationIssue] = []
        source_types = {source_ref.source_type for source_ref in package.source_refs}
        for required_source in plan.required_sources:
            if required_source not in source_types:
                issues.append(
                    ValidationIssue(
                        code="missing_required_source",
                        message=f"required source is missing: {required_source}",
                    )
                )
        for requirement in package.missing_requirements:
            issues.append(
                ValidationIssue(
                    code=requirement.requirement_type,
                    message=requirement.message,
                )
            )
        figure_keys = {artifact.artifact_id for artifact in package.figures} | {
            str(artifact.metadata.get("figure_key"))
            for artifact in package.figures
            if artifact.metadata.get("figure_key")
        }
        for required_figure in plan.required_artifacts:
            if required_figure not in figure_keys:
                issues.append(
                    ValidationIssue(
                        code="missing_figure",
                        message=f"required figure is missing: {required_figure}",
                    )
                )
        table_keys = {
            str(table.get("table_key") or table.get("id") or "") for table in package.tables
        }
        for required_table in plan.required_tables:
            if required_table not in table_keys:
                issues.append(
                    ValidationIssue(
                        code="missing_table",
                        message=f"required table is missing: {required_table}",
                    )
                )
        if not any(
            block.text.strip() for block in content.blocks if block.block_type != "page_break"
        ):
            issues.append(
                ValidationIssue(code="section_empty", message="section has no substantive content")
            )
        heading = next(
            (block.text.strip() for block in content.blocks if block.block_type == "heading"),
            "",
        )
        if content.title != plan.title or heading != plan.title:
            issues.append(
                ValidationIssue(
                    code="heading_mismatch",
                    message=f"section heading does not match plan title: {plan.title}",
                )
            )
        placeholders = [
            block
            for block in content.blocks
            if block.metadata.get("placeholder") or "【待补充】" in block.text
        ]
        if placeholders:
            issues.append(
                ValidationIssue(
                    code="unresolved_placeholder",
                    message="section still contains an unresolved placeholder",
                )
            )
        if numeric_validation is not None and not numeric_validation.valid:
            issues.extend(
                ValidationIssue(code="unsupported_numeric_claim", message=error)
                for error in numeric_validation.errors
            )
        if citation_validation is not None and not citation_validation.valid:
            issues.extend(
                ValidationIssue(code="invalid_citation", message=error)
                for error in citation_validation.errors
            )
        if artifact_validation is not None and not artifact_validation.valid:
            issues.extend(
                ValidationIssue(code="invalid_artifact_provenance", message=error)
                for error in artifact_validation.errors
            )
        status = self._status(issues, package)
        return SectionValidationResult(status=status, valid=status == "passed", issues=issues)

    @staticmethod
    def _status(
        issues: list[ValidationIssue], package: SectionEvidencePackage
    ) -> SectionValidationStatus:
        if not issues:
            return "passed"
        if any(
            issue.code
            in {
                "unsupported_numeric_claim",
                "invalid_citation",
                "invalid_artifact_provenance",
                "source_conflict",
            }
            for issue in issues
        ):
            return "failed_validation"
        if any(
            requirement.resolution == "waiting_user" for requirement in package.missing_requirements
        ):
            return "waiting_user"
        if any(
            issue.code.startswith("missing_") or issue.code == "unresolved_placeholder"
            for issue in issues
        ):
            return "waiting_source"
        return "repair"


class CrossSectionValidator:
    """Check report-wide fact, unit, figure and table consistency."""

    def validate(
        self,
        sections: Iterable[SectionReview],
        facts: FactRegistry | Iterable[ReportFact],
        *,
        known_figure_keys: set[str] | None = None,
        known_table_keys: set[str] | None = None,
    ) -> CrossSectionValidationResult:
        reviews = list(sections)
        fact_list = facts.all() if isinstance(facts, FactRegistry) else list(facts)
        issues: list[ValidationIssue] = []
        by_key: dict[str, list[ReportFact]] = {}
        for fact in fact_list:
            by_key.setdefault(fact.fact_key, []).append(fact)
        for fact_key, entries in by_key.items():
            value_keys = {self._value_key(fact) for fact in entries}
            unit_keys = {fact.unit for fact in entries}
            if len(value_keys) > 1:
                issues.append(
                    ValidationIssue(
                        code="source_conflict",
                        message=f"fact {fact_key} has conflicting values across sources",
                    )
                )
            elif len(unit_keys) > 1:
                issues.append(
                    ValidationIssue(
                        code="unit_conflict",
                        message=f"fact {fact_key} has inconsistent units",
                    )
                )
        for review in reviews:
            numeric_result = NumericFactValidator().validate(review.claims, fact_list)
            if not numeric_result.valid:
                issues.extend(
                    ValidationIssue(
                        code="unsupported_numeric_claim",
                        message=f"{review.section_key}: {error}",
                    )
                    for error in numeric_result.errors
                )
            self._check_refs(
                review,
                issues,
                known_figure_keys or set(),
                known_table_keys or set(),
            )
        status: Literal["passed", "source_conflict", "failed_validation"] = "passed"
        if any(issue.code == "source_conflict" for issue in issues):
            status = "source_conflict"
        elif issues:
            status = "failed_validation"
        return CrossSectionValidationResult(status=status, valid=not issues, issues=issues)

    @staticmethod
    def _check_refs(
        review: SectionReview,
        issues: list[ValidationIssue],
        known_figure_keys: set[str],
        known_table_keys: set[str],
    ) -> None:
        for block in review.content.blocks:
            if block.block_type == "figure_ref" and block.ref_key not in known_figure_keys:
                issues.append(
                    ValidationIssue(
                        code="missing_figure_reference",
                        message=f"{review.section_key}: unknown figure reference {block.ref_key}",
                    )
                )
            if block.block_type == "table_ref" and block.ref_key not in known_table_keys:
                issues.append(
                    ValidationIssue(
                        code="missing_table_reference",
                        message=f"{review.section_key}: unknown table reference {block.ref_key}",
                    )
                )

    @staticmethod
    def _value_key(fact: ReportFact) -> str:
        return json.dumps(
            {"value": fact.value, "unit": fact.unit},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
