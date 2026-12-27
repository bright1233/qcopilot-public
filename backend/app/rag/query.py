from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.rag.metadata import GeologyLexicon


class RetrievalQuery(BaseModel):
    search_query: str
    keywords: list[str] = Field(default_factory=list)
    entities: dict[str, list[str]] = Field(default_factory=dict)
    metadata_filters: dict[str, Any] = Field(default_factory=dict)
    time_filter: dict[str, Any] | None = None
    document_type_filter: list[str] = Field(default_factory=list)
    need_exact_term: bool = False
    expanded_queries: list[str] = Field(default_factory=list)


class QueryAnalyzer:
    _EXACT = re.compile(r"\b(?:ZK[\w-]+|\d{2}[A-Z]\d{2}-\d{2}|F\d+|[JKTQP]\d+[a-z]?)\b")

    def __init__(self, lexicon: GeologyLexicon | None = None) -> None:
        self.lexicon = lexicon or GeologyLexicon()

    def analyze(self, query: str) -> RetrievalQuery:
        exact_terms = list(dict.fromkeys(self._EXACT.findall(query)))
        entities: dict[str, list[str]] = {}
        for category in ("minerals", "regions", "structures", "alterations", "lithologies"):
            matches = self.lexicon.match(query, category)
            if matches:
                entities[category] = matches
        document_types = self.lexicon.match(query, "document_types")
        keywords = list(dict.fromkeys([*exact_terms, *self.lexicon.match(query)]))
        return RetrievalQuery(
            search_query=query,
            keywords=keywords,
            entities=entities,
            metadata_filters={"mineral": entities.get("minerals", [])}
            if entities.get("minerals")
            else {},
            document_type_filter=document_types,
            need_exact_term=bool(exact_terms),
            expanded_queries=self.lexicon.expand(query),
        )

    def validate_structured(self, value: dict[str, Any]) -> RetrievalQuery:
        return RetrievalQuery.model_validate(value)
