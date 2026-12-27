"""Canonical placeholder lexing for DOCX templates and rendered artifacts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

from pydantic import Field

from app.reporting.domain import DomainModel

PlaceholderSyntax = Literal["modern", "legacy", "legacy_marker"]


class PlaceholderToken(DomainModel):
    """A placeholder occurrence with its original source spelling preserved."""

    key: str = Field(min_length=1)
    raw: str = Field(min_length=1)
    syntax: PlaceholderSyntax
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class PlaceholderLexer:
    """Recognize both current and historical placeholder spellings.

    The renderer must fail closed for all three forms. The legacy forms are
    recognized for migration and for detecting already-rendered bad artifacts;
    new templates should use the modern ``{{key}}`` form.
    """

    _PATTERNS: tuple[tuple[PlaceholderSyntax, re.Pattern[str]], ...] = (
        ("modern", re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")),
        ("legacy", re.compile(r"【待补充：([^】]+)】")),
        ("legacy_marker", re.compile(r"【待补充】")),
    )

    def scan(self, text: str) -> list[PlaceholderToken]:
        candidates: list[PlaceholderToken] = []
        for syntax, pattern in self._PATTERNS:
            for match in pattern.finditer(text):
                key = match.group(1).strip() if match.lastindex else "__unresolved__"
                candidates.append(
                    PlaceholderToken(
                        key=key,
                        raw=match.group(0),
                        syntax=syntax,
                        start=match.start(),
                        end=match.end(),
                    )
                )
        candidates.sort(key=lambda item: (item.start, item.end))
        result: list[PlaceholderToken] = []
        last_end = -1
        for token in candidates:
            if token.start < last_end:
                continue
            result.append(token)
            last_end = token.end
        return result

    def contains(self, text: str) -> bool:
        return bool(self.scan(text))

    def keys(self, text: str) -> list[str]:
        return [token.key for token in self.scan(text)]

    def replace(self, text: str, bindings: Mapping[str, object]) -> str:
        tokens = self.scan(text)
        if not tokens:
            return text
        pieces: list[str] = []
        cursor = 0
        for token in tokens:
            pieces.append(text[cursor : token.start])
            if token.key in bindings:
                pieces.append(str(bindings[token.key]))
            else:
                pieces.append(token.raw)
            cursor = token.end
        pieces.append(text[cursor:])
        return "".join(pieces)


placeholder_lexer = PlaceholderLexer()
