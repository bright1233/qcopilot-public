from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, Field


class EvidenceCandidate(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    content: str
    heading_path: list[str] = Field(default_factory=list)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    token_count: int = Field(default=0, ge=0)
    retrieval_scores: dict[str, float] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    content_hash: str = ""
    knowledge_base_id: str | None = None
    knowledge_base_name: str | None = None
    chunk_position: int | None = None


class Evidence(BaseModel):
    evidence_id: str
    chunk_id: str
    document_id: str
    document_title: str
    heading_path: list[str] = Field(default_factory=list)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    content: str
    retrieval_scores: dict[str, float] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    knowledge_base_id: str | None = None
    knowledge_base_name: str | None = None
    chunk_position: int | None = None


class Citation(BaseModel):
    citation_id: str
    document_id: str
    document_title: str
    chunk_id: str
    heading_path: list[str] = Field(default_factory=list)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    quote_preview: str
    retrieval_score: float | None = None
    rerank_score: float | None = None
    knowledge_base_id: str | None = None
    knowledge_base_name: str | None = None
    chunk_position: int | None = None


class CitationValidationResult(BaseModel):
    valid: bool
    cited_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    citation_valid_rate: float = Field(default=1.0, ge=0, le=1)


class EvidenceBuilder:
    def __init__(
        self,
        *,
        evidence_token_budget: int = 4000,
        final_top_k: int = 8,
        chars_per_token: int = 4,
    ) -> None:
        self.evidence_token_budget = evidence_token_budget
        self.final_top_k = final_top_k
        self.chars_per_token = chars_per_token

    def build(self, candidates: Sequence[EvidenceCandidate]) -> list[Evidence]:
        ordered = sorted(
            candidates,
            key=lambda item: (
                -item.retrieval_scores.get(
                    "rerank_score", item.retrieval_scores.get("rrf_score", 0)
                ),
                item.document_id,
                item.chunk_id,
            ),
        )
        selected: list[Evidence] = []
        seen_hashes: set[str] = set()
        used_tokens = 0
        for candidate in ordered:
            content_hash = candidate.content_hash or candidate.content.strip()
            if content_hash in seen_hashes:
                continue
            tokens = candidate.token_count or self._tokens(candidate.content)
            if selected and used_tokens + tokens > self.evidence_token_budget:
                continue
            selected.append(
                Evidence(
                    evidence_id=f"E{len(selected) + 1}",
                    chunk_id=candidate.chunk_id,
                    document_id=candidate.document_id,
                    document_title=candidate.document_title,
                    heading_path=candidate.heading_path,
                    page_start=candidate.page_start,
                    page_end=candidate.page_end,
                    content=candidate.content,
                    retrieval_scores=candidate.retrieval_scores,
                    metadata=candidate.metadata,
                    knowledge_base_id=candidate.knowledge_base_id,
                    knowledge_base_name=candidate.knowledge_base_name,
                    chunk_position=candidate.chunk_position,
                )
            )
            seen_hashes.add(content_hash)
            used_tokens += tokens
            if len(selected) >= self.final_top_k:
                break
        return selected

    def _tokens(self, text: str) -> int:
        return max(1, (len(text) + self.chars_per_token - 1) // self.chars_per_token)


class CitationBuilder:
    def __init__(self, *, quote_preview_chars: int = 240) -> None:
        self.quote_preview_chars = quote_preview_chars

    def build(self, evidences: Sequence[Evidence]) -> list[Citation]:
        return [
            Citation(
                citation_id=f"C{index}",
                document_id=evidence.document_id,
                document_title=evidence.document_title,
                chunk_id=evidence.chunk_id,
                heading_path=evidence.heading_path,
                page_start=evidence.page_start,
                page_end=evidence.page_end,
                quote_preview=evidence.content[: self.quote_preview_chars],
                retrieval_score=self._score(evidence, "rrf_score"),
                rerank_score=self._score(evidence, "rerank_score"),
                knowledge_base_id=evidence.knowledge_base_id,
                knowledge_base_name=evidence.knowledge_base_name,
                chunk_position=evidence.chunk_position,
            )
            for index, evidence in enumerate(evidences, start=1)
        ]

    @staticmethod
    def _score(evidence: Evidence, key: str) -> float | None:
        value = evidence.retrieval_scores.get(key)
        return float(value) if value is not None else None


class CitationValidator:
    _CITATION_PATTERN = re.compile(r"\[(C\d+)\]")

    def validate(
        self,
        answer: str,
        evidences: Sequence[Evidence],
        citations: Sequence[Citation],
        *,
        page_counts: dict[str, int] | None = None,
        page_verifier: Callable[[Citation], bool] | None = None,
        require_citations: bool = True,
    ) -> CitationValidationResult:
        errors: list[str] = []
        evidence_by_chunk = {evidence.chunk_id: evidence for evidence in evidences}
        citation_by_id = {citation.citation_id: citation for citation in citations}
        answer_ids = list(dict.fromkeys(self._CITATION_PATTERN.findall(answer)))
        if require_citations and evidences and not answer_ids:
            errors.append("answer contains evidence but no citation IDs")
        for citation_id in answer_ids:
            citation = citation_by_id.get(citation_id)
            if citation is None:
                errors.append(f"unknown citation: {citation_id}")
                continue
            evidence = evidence_by_chunk.get(citation.chunk_id)
            if evidence is None:
                errors.append(f"citation {citation_id} does not map to evidence")
                continue
            if citation.document_id != evidence.document_id:
                errors.append(f"citation {citation_id} document mismatch")
            if citation.page_start is None or citation.page_start < 1:
                errors.append(f"citation {citation_id} has no valid page")
            if citation.page_end is not None and citation.page_end < citation.page_start:
                errors.append(f"citation {citation_id} page range is invalid")
            max_page = (page_counts or {}).get(citation.document_id)
            if max_page is not None and (citation.page_end or citation.page_start or 0) > max_page:
                errors.append(f"citation {citation_id} page exceeds source document")
            if page_verifier is not None and not page_verifier(citation):
                errors.append(f"citation {citation_id} failed page verification")
        valid = not errors
        citation_valid_rate = (
            1.0
            if not answer_ids
            else max(
                0.0,
                (len(answer_ids) - sum("unknown citation" in error for error in errors))
                / len(answer_ids),
            )
        )
        return CitationValidationResult(
            valid=valid,
            cited_ids=answer_ids,
            errors=errors,
            citation_valid_rate=citation_valid_rate,
        )
