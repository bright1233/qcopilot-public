"""Report-level numeric Fact audit and traceable appendix projection."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import Field

from app.reporting.assembler import ReportDocumentIR
from app.reporting.claims import ClaimExtractor, NumericFactValidator, NumericValidationResult
from app.reporting.domain import DomainModel, ReportFact
from app.reporting.registries import FactRegistry
from app.reporting.section_generator import ContentBlock

FactAuditStatus = Literal["resolved", "waiting_source"]


class FactAuditResult(DomainModel):
    status: FactAuditStatus
    document: ReportDocumentIR | None = None
    numeric_validation: NumericValidationResult
    fact_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class FactAuditRenderer:
    """Validate numeric claims across all sections and append the audit trail."""

    def audit(
        self,
        document: ReportDocumentIR,
        facts: FactRegistry | Iterable[ReportFact],
    ) -> FactAuditResult:
        fact_registry = facts if isinstance(facts, FactRegistry) else self._registry(facts)
        claims = []
        for section in document.sections:
            extracted = ClaimExtractor().extract(
                section,
                report_version_id="render",
                section_id=section.section_key,
            )
            claims.extend(extracted.claims)
        numeric = NumericFactValidator().validate(claims, fact_registry)
        errors = list(numeric.errors)
        matched_fact_ids = list(
            dict.fromkeys(
                fact_id
                for claim in numeric.claims
                for fact_id in claim.matched_fact_ids
            )
        )
        for fact in fact_registry.all():
            lookup = fact_registry.lookup(fact.fact_key)
            if lookup.status == "source_conflict":
                errors.append(f"source_conflict for fact key: {fact.fact_key}")
        status: FactAuditStatus = "resolved" if not errors else "waiting_source"
        if status == "waiting_source":
            return FactAuditResult(
                status=status,
                numeric_validation=numeric,
                fact_ids=matched_fact_ids,
                errors=errors,
            )
        blocks = [
            block
            for block in document.blocks
            if not block.metadata.get("fact_audit_appendix")
        ]
        if numeric.numeric_claim_count:
            blocks.extend(self._appendix(claims, numeric, fact_registry))
        return FactAuditResult(
            status="resolved",
            document=document.model_copy(update={"blocks": blocks}),
            numeric_validation=numeric,
            fact_ids=matched_fact_ids,
        )

    @staticmethod
    def _registry(facts: Iterable[ReportFact]) -> FactRegistry:
        registry = FactRegistry()
        for fact in facts:
            registry.register(fact)
        return registry

    @staticmethod
    def _appendix(
        claims: list,
        numeric: NumericValidationResult,
        registry: FactRegistry,
    ) -> list[ContentBlock]:
        results = {item.claim_id: item for item in numeric.claims}
        blocks = [
            ContentBlock(
                block_type="heading",
                text="数值事实审计表",
                style_role="h1",
                metadata={"fact_audit_appendix": True},
            )
        ]
        for claim in claims:
            if claim.claim_type != "numeric":
                continue
            result = results[claim.id]
            source_ids: list[str] = []
            for fact_id in result.matched_fact_ids:
                fact = next((item for item in registry.all() if item.id == fact_id), None)
                if fact is not None:
                    source_ids.append(f"{fact.source_ref.source_type}:{fact.source_ref.source_id}")
            text = (
                f"Claim：{claim.text}｜Fact IDs：{', '.join(result.matched_fact_ids) or '无'}｜"
                f"Source Ref：{', '.join(source_ids) or '无'}｜状态："
                f"{'valid' if result.valid else 'invalid'}"
            )
            blocks.append(
                ContentBlock(
                    block_type="paragraph",
                    text=text,
                    fact_ids=result.matched_fact_ids,
                    source_refs=list(claim.source_refs),
                    metadata={"fact_audit_appendix": True, "claim_id": claim.id},
                )
            )
        return blocks
