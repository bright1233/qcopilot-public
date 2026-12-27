"""Project real Stage 5 citations into body markers and a traceable appendix."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

from pydantic import Field

from app.reporting.assembler import ReportDocumentIR
from app.reporting.domain import DomainModel
from app.reporting.registries import EvidenceRecord
from app.reporting.section_generator import ContentBlock

CitationProjectionStatus = Literal["resolved", "waiting_source"]
_CITATION_MARKER = re.compile(r"\[([A-Za-z][A-Za-z0-9_-]*)\]")


class CitationProjectionResult(DomainModel):
    status: CitationProjectionStatus
    document: ReportDocumentIR | None = None
    citation_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class CitationRenderer:
    """Enforce that every visible citation points to a real evidence record."""

    def project(
        self,
        document: ReportDocumentIR,
        evidence: Mapping[str, EvidenceRecord],
    ) -> CitationProjectionResult:
        base_blocks = [
            block
            for block in document.blocks
            if not block.metadata.get("citation_appendix")
        ]
        projected: list[ContentBlock] = []
        citation_ids: list[str] = []
        errors: list[str] = []
        for block in base_blocks:
            markers = list(dict.fromkeys(_CITATION_MARKER.findall(block.text)))
            declared = list(dict.fromkeys([*block.citation_ids, *markers]))
            for citation_id in declared:
                if citation_id not in evidence:
                    errors.append(f"citation is not registered: {citation_id}")
                    continue
                if citation_id not in citation_ids:
                    citation_ids.append(citation_id)
            if declared:
                missing_markers = [
                    citation_id
                    for citation_id in block.citation_ids
                    if citation_id not in markers
                ]
                if missing_markers:
                    block = block.model_copy(
                        update={
                            "text": " ".join(
                                f"[{citation_id}]" for citation_id in missing_markers
                            )
                            + (f" {block.text}" if block.text else ""),
                            "citation_ids": declared,
                        }
                    )
            projected.append(block)

        if errors:
            return CitationProjectionResult(
                status="waiting_source",
                citation_ids=citation_ids,
                errors=errors,
            )
        if citation_ids:
            projected.extend(self._appendix(citation_ids, evidence))
        return CitationProjectionResult(
            status="resolved",
            document=document.model_copy(update={"blocks": projected}),
            citation_ids=citation_ids,
        )

    @staticmethod
    def _appendix(
        citation_ids: list[str], evidence: Mapping[str, EvidenceRecord]
    ) -> list[ContentBlock]:
        blocks = [
            ContentBlock(
                block_type="heading",
                text="数据来源与证据",
                style_role="h1",
                metadata={"citation_appendix": True},
            )
        ]
        for citation_id in citation_ids:
            record = evidence[citation_id]
            page = f"{record.page_start}"
            if record.page_end is not None:
                page = f"{record.page_start}-{record.page_end}"
            quote = str(record.evidence.get("content") or "").replace("\n", " ").strip()
            quote_preview = quote[:160] + ("…" if len(quote) > 160 else "")
            source_version = record.source_ref.source_version or str(
                record.citation.get("source_version") or ""
            )
            text = (
                f"{citation_id}｜文档：{record.document_title}（{record.document_id}）｜"
                f"chunk：{record.chunk_id}｜页码：{page}"
            )
            if source_version:
                text += f"｜版本：{source_version}"
            if quote_preview:
                text += f"｜证据摘要：{quote_preview}"
            blocks.append(
                ContentBlock(
                    block_type="paragraph",
                    text=text,
                    citation_ids=[citation_id],
                    source_refs=[record.source_ref],
                    metadata={"citation_appendix": True, "citation_id": citation_id},
                )
            )
        return blocks
