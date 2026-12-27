"""Document-level fail-closed validation before a report Artifact becomes healthy."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import Field

from app.reporting.domain import DomainModel
from app.reporting.placeholders import placeholder_lexer

DocumentValidationStatus = Literal["valid", "invalid"]
_HEADING = re.compile(r"^Heading\s*\d+$", re.IGNORECASE)
_NUMBER_PREFIX = re.compile(r"^\s*(?:\d+(?:\.\d+)*)[\s、.．:：-]*(.*)$")
_DEBUG_MARKER = re.compile(r"\b(?:TODO|FIXME)\b|待补充", re.IGNORECASE)


class DocumentValidationResult(DomainModel):
    status: DocumentValidationStatus
    path: str
    checksum: str = ""
    zip_ok: bool = False
    reopened: bool = False
    paragraph_count: int = 0
    table_count: int = 0
    image_count: int = 0
    unresolved_placeholders: list[str] = Field(default_factory=list)
    debug_markers: list[str] = Field(default_factory=list)
    duplicate_headings: list[str] = Field(default_factory=list)
    missing_image_alt_count: int = 0
    missing_table_header_count: int = 0
    missing_citation_ids: list[str] = Field(default_factory=list)
    missing_fact_ids: list[str] = Field(default_factory=list)
    missing_artifact_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DocumentArtifactValidator:
    """Re-open and audit the final DOCX, not only the pre-render IR."""

    def validate(
        self,
        path: str | Path,
        *,
        expected_citation_ids: Iterable[str] = (),
        expected_fact_ids: Iterable[str] = (),
        expected_artifact_ids: Iterable[str] = (),
    ) -> DocumentValidationResult:
        target = Path(path)
        errors: list[str] = []
        checksum = ""
        zip_ok = False
        reopened = False
        document = None
        try:
            content = target.read_bytes()
            checksum = hashlib.sha256(content).hexdigest()
            with zipfile.ZipFile(io.BytesIO(content)) as package:
                bad_file = package.testzip()
                if bad_file is not None:
                    errors.append(f"DOCX ZIP entry is corrupt: {bad_file}")
                else:
                    zip_ok = True
            if zip_ok:
                from docx import Document

                document = Document(io.BytesIO(content))
                reopened = True
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
            errors.append(f"DOCX cannot be opened: {exc}")

        if document is None:
            return DocumentValidationResult(
                status="invalid",
                path=str(target),
                checksum=checksum,
                zip_ok=zip_ok,
                reopened=reopened,
                errors=errors,
            )

        paragraphs = list(self._all_paragraphs(document))
        text = "\n".join(paragraph.text for paragraph in paragraphs)
        unresolved = sorted(
            {
                token.raw
                for paragraph in paragraphs
                for token in placeholder_lexer.scan(paragraph.text)
            }
        )
        debug_markers = sorted(
            {
                match.group(0)
                for paragraph in paragraphs
                for match in _DEBUG_MARKER.finditer(paragraph.text)
            }
        )
        duplicate_headings = self._duplicate_headings(paragraphs)
        missing_image_alt_count = sum(
            not str(
                shape._inline.docPr.get("descr")
                or shape._inline.docPr.get("title")
                or ""
            ).strip()
            for shape in document.inline_shapes
        )
        missing_table_header_count = sum(
            not self._has_table_header(table.rows[0]) if table.rows else True
            for table in document.tables
        )
        expected_citations = list(dict.fromkeys(expected_citation_ids))
        expected_facts = list(dict.fromkeys(expected_fact_ids))
        expected_artifacts = list(dict.fromkeys(expected_artifact_ids))
        missing_citations = [item for item in expected_citations if item not in text]
        missing_facts = [item for item in expected_facts if item not in text]
        alt_text = "\n".join(
            str(shape._inline.docPr.get("descr") or "") for shape in document.inline_shapes
        )
        missing_artifacts = [
            item for item in expected_artifacts if item not in text and item not in alt_text
        ]
        if not zip_ok:
            errors.append("DOCX ZIP validation failed")
        if not reopened:
            errors.append("DOCX re-open validation failed")
        errors.extend(f"unresolved placeholder: {item}" for item in unresolved)
        errors.extend(f"debug marker: {item}" for item in debug_markers)
        errors.extend(f"duplicate heading: {item}" for item in duplicate_headings)
        if missing_image_alt_count:
            errors.append(f"images missing alt text: {missing_image_alt_count}")
        if missing_table_header_count:
            errors.append(f"tables missing repeatable header: {missing_table_header_count}")
        errors.extend(f"citation missing from DOCX: {item}" for item in missing_citations)
        errors.extend(f"fact ID missing from DOCX: {item}" for item in missing_facts)
        errors.extend(f"artifact ID missing from DOCX: {item}" for item in missing_artifacts)
        return DocumentValidationResult(
            status="valid" if not errors else "invalid",
            path=str(target),
            checksum=checksum,
            zip_ok=zip_ok,
            reopened=reopened,
            paragraph_count=len(paragraphs),
            table_count=len(document.tables),
            image_count=len(document.inline_shapes),
            unresolved_placeholders=unresolved,
            debug_markers=debug_markers,
            duplicate_headings=duplicate_headings,
            missing_image_alt_count=missing_image_alt_count,
            missing_table_header_count=missing_table_header_count,
            missing_citation_ids=missing_citations,
            missing_fact_ids=missing_facts,
            missing_artifact_ids=missing_artifacts,
            errors=errors,
        )

    @staticmethod
    def _all_paragraphs(document: object):
        yield from document.paragraphs
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from cell.paragraphs
        for section in document.sections:
            yield from section.header.paragraphs
            yield from section.footer.paragraphs

    @staticmethod
    def _duplicate_headings(paragraphs: Iterable[object]) -> list[str]:
        labels: dict[str, int] = {}
        for paragraph in paragraphs:
            style = getattr(paragraph.style, "name", "") if paragraph.style else ""
            if not _HEADING.match(style) or not paragraph.text.strip():
                continue
            text = re.sub(r"\s+", "", paragraph.text.strip())
            match = _NUMBER_PREFIX.match(text)
            label = match.group(1) if match else text
            labels[label] = labels.get(label, 0) + 1
        return sorted(label for label, count in labels.items() if count > 1)

    @staticmethod
    def _has_table_header(row: object) -> bool:
        from docx.oxml.ns import qn

        tr_pr = row._tr.get_or_add_trPr()
        return tr_pr.find(qn("w:tblHeader")) is not None
