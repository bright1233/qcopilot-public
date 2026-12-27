"""Compile an approved DOCX template into a clean report body skeleton."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TemplateCompileResult:
    status: str
    removed_body_elements: int = 0
    preserved_section_properties: int = 0
    error: str = ""


class TemplateCompiler:
    """Remove source body content while preserving package-level layout metadata."""

    def compile_document(self, document: Any) -> TemplateCompileResult:
        try:
            body = document._element.body
            removed = 0
            preserved_section_properties = 0
            for child in list(body):
                if self._is_section_properties(child):
                    preserved_section_properties += 1
                    continue
                body.remove(child)
                removed += 1
            return TemplateCompileResult(
                status="compiled",
                removed_body_elements=removed,
                preserved_section_properties=preserved_section_properties,
            )
        except (AttributeError, TypeError, ValueError) as exc:
            return TemplateCompileResult(status="failed", error=f"template compile failed: {exc}")

    @staticmethod
    def _is_section_properties(element: Any) -> bool:
        return str(getattr(element, "tag", "")).endswith("}sectPr")
