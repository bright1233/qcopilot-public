from __future__ import annotations

import re
import unicodedata
from collections import Counter

from app.rag.schemas import ParsedDocument

_PROTECTED_TOKEN = re.compile(
    r"(?i)(?:\b(?:Au|Ag|Cu|Pb|Zn)\b|\b(?:g/t|ppm|ppb)\b|"
    r"\bNE\s*\d{1,3}(?:\.\d+)?°?\b|\bZK[\w-]+\b|"
    r"\b\d+[A-Z][A-Z0-9-]*\b|\b[A-Z]\d+[a-z]?\b|"
    r"\b[A-Z][a-z]?\d{1,3}(?:[A-Z][a-z]?\d{1,3})*\b)"
)


class GeologyTextNormalizer:
    """Conservative text cleaner that protects high-value geology tokens."""

    def normalize(self, text: str) -> str:
        if not text:
            return ""
        protected: dict[str, str] = {}

        def protect(match: re.Match[str]) -> str:
            key = f"\uE000{len(protected)}\uE001"
            protected[key] = match.group(0)
            return key

        value = unicodedata.normalize("NFC", text)
        value = _PROTECTED_TOKEN.sub(protect, value)
        value = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", value)
        value = re.sub(r"[ \t\u00a0]+", " ", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
        value = "\n".join(line.rstrip() for line in value.splitlines()).strip()
        for key, original in protected.items():
            value = value.replace(key, original)
        return value

    def remove_repeated_headers_footers(self, pages: list[str]) -> list[str]:
        if len(pages) < 2:
            return [self.normalize(page) for page in pages]
        first_lines = [self._edge_line(page, first=True) for page in pages]
        last_lines = [self._edge_line(page, first=False) for page in pages]
        threshold = max(2, (len(pages) + 1) // 2)
        repeated_headers = {
            value for value, count in Counter(first_lines).items() if value and count >= threshold
        }
        repeated_footers = {
            value for value, count in Counter(last_lines).items() if value and count >= threshold
        }
        cleaned: list[str] = []
        for page in pages:
            lines = self.normalize(page).splitlines()
            if lines and lines[0] in repeated_headers:
                lines.pop(0)
            if lines and lines[-1] in repeated_footers:
                lines.pop()
            cleaned.append("\n".join(lines).strip())
        return cleaned

    @staticmethod
    def _edge_line(page: str, *, first: bool) -> str:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        return lines[0] if first and lines else lines[-1] if lines else ""


class DocumentCleaner:
    def __init__(self, normalizer: GeologyTextNormalizer | None = None) -> None:
        self.normalizer = normalizer or GeologyTextNormalizer()

    def clean(self, document: ParsedDocument) -> ParsedDocument:
        cleaned_elements = [
            element.model_copy(update={"text": self.normalizer.normalize(element.text)})
            for element in document.elements
        ]
        cleaned_pages = self.normalizer.remove_repeated_headers_footers(
            [page.text for page in document.pages]
        )
        pages = [
            page.model_copy(update={"text": cleaned_pages[index]})
            for index, page in enumerate(document.pages)
        ]
        return document.model_copy(update={"pages": pages, "elements": cleaned_elements}, deep=True)
