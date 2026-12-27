"""Claim extraction and strict numeric fact validation for generated sections."""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import Field

from app.reporting.domain import DomainModel, ReportClaim, ReportFact, SourceRef
from app.reporting.registries import FactRegistry
from app.reporting.section_generator import ContentBlock, ReportContentIR

# The left boundary excludes identifiers such as ``result-17`` and ``C-17``.
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.-])[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"(?:\s*(?:%|％|°|度|km²|km2|m²|m2|km|m|mm|MPa|g/t|ppm|ppb))?"
)
_DATE = re.compile(r"(?<![A-Za-z0-9_.-])\d{4}-\d{1,2}-\d{1,2}(?![A-Za-z0-9_.-])")


class ClaimExtractionResult(DomainModel):
    claims: list[ReportClaim] = Field(default_factory=list)
    numeric_claim_count: int = 0
    unsupported_numeric_claim_count: int = 0


class NumericClaimResult(DomainModel):
    claim_id: str
    valid: bool
    literals: list[str] = Field(default_factory=list)
    matched_fact_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class NumericValidationResult(DomainModel):
    valid: bool
    numeric_claim_count: int
    unsupported_numeric_claim_count: int
    unsupported_numeric_claim_rate: float = Field(ge=0, le=1)
    claims: list[NumericClaimResult] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ClaimExtractor:
    """Extract claims from renderer-neutral blocks without inventing sources."""

    def extract(
        self,
        content: ReportContentIR,
        *,
        report_version_id: str,
        section_id: str,
    ) -> ClaimExtractionResult:
        claims: list[ReportClaim] = []
        numeric_count = 0
        unsupported_numeric_count = 0
        for block in content.blocks:
            if not self._is_claim_block(block):
                continue
            text = block.text.strip()
            if not text:
                continue
            claim_type = self._claim_type(block)
            is_numeric = claim_type == "numeric"
            if is_numeric:
                numeric_count += 1
            status: str = "pending"
            validation: dict[str, Any] = {"extracted_from": block.block_type}
            if is_numeric and not block.source_refs:
                status = "invalid"
                unsupported_numeric_count += 1
                validation["error"] = "numeric claim has no SourceRef"
            claim = ReportClaim(
                report_version_id=report_version_id,
                section_id=section_id,
                claim_type=claim_type,
                text=text,
                source_refs=list(block.source_refs),
                validation_status=status,  # type: ignore[arg-type]
                validation=validation,
            )
            claims.append(claim)
        return ClaimExtractionResult(
            claims=claims,
            numeric_claim_count=numeric_count,
            unsupported_numeric_claim_count=unsupported_numeric_count,
        )

    @staticmethod
    def _is_claim_block(block: ContentBlock) -> bool:
        return block.block_type in {
            "paragraph",
            "bullet_list",
            "numbered_list",
            "quote",
            "figure_ref",
            "table_ref",
        }

    @classmethod
    def _claim_type(cls, block: ContentBlock) -> str:
        if block.block_type == "figure_ref":
            return "spatial"
        if block.block_type == "table_ref":
            return "derived"
        if cls._contains_number(block.text):
            return "numeric"
        if block.block_type == "quote":
            return "document_fact"
        if any(token in block.text for token in ("建议", "应当", "应采取", "推荐")):
            return "recommendation"
        if any(token in block.text for token in ("稳定性", "风险", "评价", "表明")):
            return "interpretation"
        return "categorical"

    @staticmethod
    def _contains_number(text: str) -> bool:
        return bool(_NUMBER.search(text) or _DATE.search(text))


class NumericFactValidator:
    """Require every numeric claim to match a fact with the same SourceRef."""

    def validate(
        self,
        claims: Iterable[ReportClaim],
        facts: FactRegistry | Iterable[ReportFact],
    ) -> NumericValidationResult:
        fact_list = facts.all() if isinstance(facts, FactRegistry) else list(facts)
        numeric_claims = [claim for claim in claims if claim.claim_type == "numeric"]
        results: list[NumericClaimResult] = []
        errors: list[str] = []
        for claim in numeric_claims:
            result = self._validate_claim(claim, fact_list)
            results.append(result)
            claim.validation_status = "valid" if result.valid else "invalid"
            claim.validation = {
                **claim.validation,
                "numeric_literals": result.literals,
                "matched_fact_ids": result.matched_fact_ids,
                "errors": result.errors,
            }
            errors.extend(f"{claim.id}: {error}" for error in result.errors)
        unsupported = sum(not result.valid for result in results)
        count = len(results)
        return NumericValidationResult(
            valid=unsupported == 0,
            numeric_claim_count=count,
            unsupported_numeric_claim_count=unsupported,
            unsupported_numeric_claim_rate=unsupported / count if count else 0.0,
            claims=results,
            errors=errors,
        )

    def _validate_claim(self, claim: ReportClaim, facts: list[ReportFact]) -> NumericClaimResult:
        literals = self._literals(claim.text)
        if not claim.source_refs:
            return NumericClaimResult(
                claim_id=claim.id,
                valid=False,
                literals=literals,
                errors=["numeric claim has no SourceRef"],
            )
        source_keys = {self._source_key(item) for item in claim.source_refs}
        candidates = [fact for fact in facts if self._source_key(fact.source_ref) in source_keys]
        if not candidates:
            return NumericClaimResult(
                claim_id=claim.id,
                valid=False,
                literals=literals,
                errors=["no registered fact uses a claim SourceRef"],
            )
        conflicting_keys = {
            fact.fact_key
            for fact in candidates
            if len(
                {self._value_key(other) for other in candidates if other.fact_key == fact.fact_key}
            )
            > 1
        }
        if conflicting_keys:
            return NumericClaimResult(
                claim_id=claim.id,
                valid=False,
                literals=literals,
                matched_fact_ids=[fact.id for fact in candidates],
                errors=[f"source_conflict for fact keys: {sorted(conflicting_keys)}"],
            )
        unmatched: list[str] = []
        used: list[str] = []
        for literal in literals:
            if any(self._literal_matches_fact(literal, fact) for fact in candidates):
                used.extend(
                    fact.id
                    for fact in candidates
                    if self._literal_matches_fact(literal, fact) and fact.id not in used
                )
            else:
                unmatched.append(literal)
        if unmatched:
            return NumericClaimResult(
                claim_id=claim.id,
                valid=False,
                literals=literals,
                matched_fact_ids=used,
                errors=[
                    f"numeric literal is unsupported by registered facts: {item}"
                    for item in unmatched
                ],
            )
        return NumericClaimResult(
            claim_id=claim.id,
            valid=True,
            literals=literals,
            matched_fact_ids=used,
        )

    @staticmethod
    def _literals(text: str) -> list[str]:
        dates = _DATE.findall(text)
        if dates:
            return dates
        return [item.group(0).strip() for item in _NUMBER.finditer(text)]

    @staticmethod
    def _source_key(source_ref: SourceRef) -> tuple[str, str, str | None]:
        return source_ref.source_type, source_ref.source_id, source_ref.source_version

    @staticmethod
    def _value_key(fact: ReportFact) -> str:
        return f"{fact.value!r}|{fact.unit or ''}"

    @staticmethod
    def _literal_matches_fact(literal: str, fact: ReportFact) -> bool:
        raw_value = fact.value
        if isinstance(raw_value, bool):
            return False
        numeric_match = re.match(r"[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?", literal.strip())
        numeric_text = numeric_match.group(0) if numeric_match else literal
        try:
            literal_decimal = Decimal(numeric_text.replace(",", ""))
            value_decimal = Decimal(str(raw_value))
        except (InvalidOperation, ValueError, TypeError):
            return literal.strip() in str(raw_value)
        if "%" in literal or "％" in literal:
            if fact.unit in {"%", "％", "percent", "百分比"}:
                return abs(literal_decimal - value_decimal) <= NumericFactValidator._tolerance(
                    value_decimal
                )
            return abs(
                literal_decimal / Decimal(100) - value_decimal
            ) <= NumericFactValidator._tolerance(value_decimal)
        return abs(literal_decimal - value_decimal) <= NumericFactValidator._tolerance(
            value_decimal
        )

    @staticmethod
    def _tolerance(value: Decimal) -> Decimal:
        return max(Decimal("0.000000001"), abs(value) * Decimal("0.000000001"))
