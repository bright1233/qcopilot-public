"""Audit a generated DOCX fixture without mutating the document.

This is a Stage 7 baseline tool. It intentionally reports defects instead of
trying to repair them. The later DocumentArtifactValidator may reuse these
checks, but this script remains a readable fixture-audit entry point.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from docx import Document

LEGACY_PLACEHOLDER = re.compile(r"【待补充：([^】]+)】")
MODERN_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
DEBUG_MARKER = re.compile(r"\b(?:TODO|FIXME|DEBUG)\b", re.IGNORECASE)
HEADING_NUMBER_PREFIX = re.compile(r"^\s*(?:\d+[.\s]*)+")
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
}


def _xml_text(value: str) -> str:
    return " ".join(value.split())


def _docx_xml(package: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    try:
        return ElementTree.fromstring(package.read(name))
    except (KeyError, ElementTree.ParseError):
        return None


def audit_docx(path: str | Path, *, render_runtime: str | None = None) -> dict[str, Any]:
    source = Path(path).resolve()
    content = source.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    with zipfile.ZipFile(source) as package:
        zip_ok = package.testzip() is None
        document_xml = _docx_xml(package, "word/document.xml")
        names = set(package.namelist())
        document_bytes = package.read("word/document.xml")
        has_comments = any(name.endswith("comments.xml") for name in names)
        has_tracked_changes = b"<w:ins" in document_bytes or b"<w:del" in document_bytes
        image_alt: list[dict[str, Any]] = []
        if document_xml is not None:
            for item in document_xml.findall(".//wp:docPr", NS):
                image_alt.append(
                    {
                        "id": item.attrib.get("id"),
                        "name": item.attrib.get("name"),
                        "title": item.attrib.get("title", ""),
                        "descr": item.attrib.get("descr", ""),
                    }
                )

    document = Document(str(source))
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    all_paragraphs = list(paragraphs)
    for table in document.tables:
        for row in table.rows:
            all_paragraphs.extend(cell.text for cell in row.cells)
    for section in document.sections:
        all_paragraphs.extend(paragraph.text for paragraph in section.header.paragraphs)
        all_paragraphs.extend(paragraph.text for paragraph in section.footer.paragraphs)

    text = "\n".join(all_paragraphs)
    headings = [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text.strip() and paragraph.style and paragraph.style.name.startswith("Heading")
    ]
    heading_counts: dict[str, int] = {}
    for heading in headings:
        heading_counts[heading] = heading_counts.get(heading, 0) + 1
    duplicate_headings = {
        heading: count for heading, count in heading_counts.items() if count > 1
    }
    heading_labels = [HEADING_NUMBER_PREFIX.sub("", heading).strip() for heading in headings]
    heading_label_counts: dict[str, int] = {}
    for label in heading_labels:
        heading_label_counts[label] = heading_label_counts.get(label, 0) + 1
    duplicate_heading_labels = {
        label: count for label, count in heading_label_counts.items() if count > 1
    }
    tables: list[dict[str, Any]] = []
    for index, table in enumerate(document.tables):
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        tables.append(
            {
                "index": index,
                "rows": len(rows),
                "columns": len(rows[0]) if rows else 0,
                "style": table.style.name if table.style else None,
                "autofit": table.autofit,
                "preview": rows[:3],
            }
        )

    legacy_occurrences = LEGACY_PLACEHOLDER.findall(text)
    modern_occurrences = MODERN_PLACEHOLDER.findall(text)
    legacy = sorted(set(legacy_occurrences))
    modern = sorted(set(modern_occurrences))
    debug_markers = sorted(set(DEBUG_MARKER.findall(text)))
    missing_alt = [item for item in image_alt if not item["title"] and not item["descr"]]
    table_header_count = 0
    if document_xml is not None:
        for table in document_xml.findall(".//w:tbl", NS):
            first_row = table.find("w:tr", NS)
            if first_row is not None and first_row.find(".//w:tblHeader", NS) is not None:
                table_header_count += 1

    return {
        "path": str(source),
        "sha256": digest,
        "size_bytes": len(content),
        "zip_ok": zip_ok,
        "paragraph_count": len(document.paragraphs),
        "non_empty_paragraph_count": sum(bool(item.strip()) for item in paragraphs),
        "table_count": len(document.tables),
        "inline_shape_count": len(document.inline_shapes),
        "section_count": len(document.sections),
        "headings": headings,
        "heading_counts": heading_counts,
        "duplicate_headings": duplicate_headings,
        "heading_labels": heading_labels,
        "duplicate_heading_labels": duplicate_heading_labels,
        "legacy_placeholders": legacy,
        "modern_placeholders": modern,
        "unresolved_placeholder_count": len(legacy_occurrences) + len(modern_occurrences),
        "unresolved_placeholder_unique_count": len(legacy) + len(modern),
        "debug_markers": debug_markers,
        "tables": tables,
        "image_alt": image_alt,
        "missing_image_alt_count": len(missing_alt),
        "table_header_count": table_header_count,
        "comments_present": has_comments,
        "tracked_changes_present": has_tracked_changes,
        "render_runtime": {
            "executable": render_runtime,
            "available": bool(render_runtime and shutil.which(render_runtime)),
            "status": (
                "ready" if render_runtime and shutil.which(render_runtime) else "blocked_runtime"
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit a Stage 7 DOCX fixture")
    parser.add_argument("docx", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--render-runtime", default="soffice")
    args = parser.parse_args()
    result = audit_docx(args.docx, render_runtime=args.render_runtime)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
