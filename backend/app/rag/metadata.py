from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.rag.schemas import ParsedDocument


class GeologyLexicon:
    """Small extensible lexicon for geology metadata and retrieval expansion."""

    DEFAULTS: dict[str, tuple[str, ...]] = {
        "minerals": ("金矿", "金", "银矿", "铜矿", "铅锌矿", "Au", "Ag", "Cu", "Pb", "Zn"),
        "elements": ("Au", "Ag", "Cu", "Pb", "Zn"),
        "lithologies": ("花岗岩", "闪长岩", "片麻岩", "大理岩", "石英岩", "变质岩"),
        "structures": ("断裂", "断层", "褶皱", "节理", "NE向断裂"),
        "alterations": ("硅化", "黄铁矿化", "绢英岩化", "钾化", "绿泥石化", "碳酸盐化"),
        "exploration_stages": ("区域地质调查", "普查", "详查", "勘探"),
        "document_types": ("详查报告", "勘查报告", "地质调查报告", "研究论文", "储量报告"),
        "regions": ("胶东", "山东", "招远", "莱州", "三山岛", "焦家"),
    }
    DEFAULT_ALIASES: dict[str, str] = {
        "金": "Au",
        "金矿": "Au",
        "断裂": "断层",
        "硅化": "silicification",
        "黄铁矿化": "pyritization",
    }

    def __init__(
        self,
        entries: dict[str, tuple[str, ...]] | None = None,
        aliases: dict[str, str] | None = None,
    ) -> None:
        self.entries = entries or self.DEFAULTS
        self.aliases = aliases or self.DEFAULT_ALIASES

    def match(self, text: str, category: str | None = None) -> list[str]:
        categories = [category] if category else list(self.entries)
        found: list[str] = []
        for name in categories:
            for term in self.entries.get(name, ()):
                pattern = re.escape(term)
                flags = re.I if any(char.isascii() and char.isalpha() for char in term) else 0
                if re.search(pattern, text, flags) and term not in found:
                    found.append(term)
        return found

    def normalize(self, term: str) -> str:
        return self.aliases.get(term, term)

    def expand(self, query: str) -> list[str]:
        values = [query]
        for source, target in self.aliases.items():
            if source in query and target not in values:
                values.append(query.replace(source, target))
        values.extend(term for term in self.match(query) if term not in values)
        return values


class GeologyMetadata(BaseModel):
    project: str | None = None
    document_type: str | None = None
    report_name: str | None = None
    mineral: list[str] = Field(default_factory=list)
    deposit_name: list[str] = Field(default_factory=list)
    region: list[str] = Field(default_factory=list)
    province: list[str] = Field(default_factory=list)
    county: list[str] = Field(default_factory=list)
    formation: list[str] = Field(default_factory=list)
    stratigraphy: list[str] = Field(default_factory=list)
    structure: list[str] = Field(default_factory=list)
    fault: list[str] = Field(default_factory=list)
    intrusion: list[str] = Field(default_factory=list)
    lithology: list[str] = Field(default_factory=list)
    orebody: list[str] = Field(default_factory=list)
    alteration: list[str] = Field(default_factory=list)
    exploration_stage: str | None = None
    geological_age: list[str] = Field(default_factory=list)
    sample_id: list[str] = Field(default_factory=list)
    borehole_id: list[str] = Field(default_factory=list)
    author: list[str] = Field(default_factory=list)
    year: int | None = None
    chapter: list[str] = Field(default_factory=list)
    section: list[str] = Field(default_factory=list)
    page: list[int] = Field(default_factory=list)
    spatial_extent: dict[str, Any] | None = None


class InferredMetadata(BaseModel):
    field: str
    value: str
    confidence: float = Field(default=0.2, ge=0, le=1)
    reason: str


class MetadataExtractionResult(BaseModel):
    metadata: GeologyMetadata
    evidence_by_field: dict[str, list[str]] = Field(default_factory=dict)
    inferred_metadata: list[InferredMetadata] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class GeologyMetadataExtractor:
    """Extract metadata in deterministic priority order with optional LLM validation."""

    def __init__(self, lexicon: GeologyLexicon | None = None) -> None:
        self.lexicon = lexicon or GeologyLexicon()

    _LIST_FIELDS = {
        "mineral",
        "deposit_name",
        "region",
        "province",
        "county",
        "formation",
        "stratigraphy",
        "structure",
        "fault",
        "intrusion",
        "lithology",
        "orebody",
        "alteration",
        "geological_age",
        "sample_id",
        "borehole_id",
        "author",
        "chapter",
        "section",
        "page",
    }

    def extract(
        self,
        document: ParsedDocument,
        *,
        structured_metadata: dict[str, Any] | None = None,
        llm_extractor: Callable[[str], dict[str, Any]] | None = None,
    ) -> MetadataExtractionResult:
        text = "\n".join(
            [
                document.title,
                *(section.title for section in document.sections),
                *(element.text for element in document.elements),
            ]
        )
        values: dict[str, Any] = {}
        evidence: dict[str, list[str]] = defaultdict(list)
        source = structured_metadata or document.metadata.get("geology_metadata") or {}
        self._apply_structured(values, evidence, source)
        self._apply_title_and_structure(values, evidence, document)
        self._apply_lexical(values, evidence, text)
        self._apply_regex(values, evidence, text)
        inferred: list[InferredMetadata] = []
        if llm_extractor is not None:
            candidate = llm_extractor(text)
            inferred.extend(self._validate_llm(values, evidence, candidate, text))
        metadata = GeologyMetadata.model_validate(values)
        return MetadataExtractionResult(
            metadata=metadata,
            evidence_by_field=dict(evidence),
            inferred_metadata=inferred,
            warnings=[],
        )

    @staticmethod
    def _append(values: dict[str, Any], field: str, value: Any) -> None:
        if value in (None, "", []):
            return
        if field in GeologyMetadataExtractor._LIST_FIELDS:
            current = values.setdefault(field, [])
            if not isinstance(current, list):
                current = [current]
                values[field] = current
            incoming = value if isinstance(value, list) else [value]
            current.extend(item for item in incoming if item not in current)
        else:
            values[field] = value

    def _apply_structured(
        self,
        values: dict[str, Any],
        evidence: dict[str, list[str]],
        source: dict[str, Any],
    ) -> None:
        for field, value in source.items():
            if field not in GeologyMetadata.model_fields:
                continue
            self._append(values, field, value)
            evidence[field].append("structured_metadata")

    def _apply_title_and_structure(
        self,
        values: dict[str, Any],
        evidence: dict[str, list[str]],
        document: ParsedDocument,
    ) -> None:
        if not values.get("report_name"):
            values["report_name"] = document.title
            evidence["report_name"].append("document_title")
        for section in document.sections:
            field = "chapter" if section.level == 1 else "section"
            self._append(values, field, section.title)
            evidence[field].append(f"page:{section.page_start}")

    def _apply_lexical(
        self,
        values: dict[str, Any],
        evidence: dict[str, list[str]],
        text: str,
    ) -> None:
        mapping = {
            "minerals": "mineral",
            "regions": "region",
            "lithologies": "lithology",
            "structures": "structure",
            "alterations": "alteration",
        }
        for category, field in mapping.items():
            matches = self.lexicon.match(text, category)
            for value in matches:
                self._append(values, field, value)
                evidence[field].append(f"lexicon:{value}")
        stages = self.lexicon.match(text, "exploration_stages")
        if stages and not values.get("exploration_stage"):
            values["exploration_stage"] = stages[0]
            evidence["exploration_stage"].append(f"lexicon:{stages[0]}")
        types = self.lexicon.match(text, "document_types")
        if types and not values.get("document_type"):
            values["document_type"] = types[0]
            evidence["document_type"].append(f"lexicon:{types[0]}")

    def _apply_regex(
        self,
        values: dict[str, Any],
        evidence: dict[str, list[str]],
        text: str,
    ) -> None:
        patterns = {
            "borehole_id": r"\bZK[\w-]+\b",
            "sample_id": r"\b\d{2}[A-Z]\d{2}-\d{2}\b",
            "fault": r"\bF\d+\b",
            "formation": r"\b(?:J|K|T|Q|P)\d+[a-z]?\b",
            "geological_age": r"\b(?:太古代|元古代|古生代|中生代|新生代)\b",
        }
        for field, pattern in patterns.items():
            for value in dict.fromkeys(re.findall(pattern, text, flags=re.I)):
                self._append(values, field, value)
                evidence[field].append(f"regex:{value}")
        years = re.findall(r"\b(19\d{2}|20\d{2})\b", text)
        if years and not values.get("year"):
            values["year"] = int(years[0])
            evidence["year"].append(f"regex:{years[0]}")

    def _validate_llm(
        self,
        values: dict[str, Any],
        evidence: dict[str, list[str]],
        candidate: dict[str, Any],
        text: str,
    ) -> list[InferredMetadata]:
        inferred: list[InferredMetadata] = []
        for field, value in candidate.items():
            if field not in GeologyMetadata.model_fields or value in (None, "", []):
                continue
            candidates = value if isinstance(value, list) else [value]
            for item in candidates:
                item_text = str(item)
                if item_text and item_text.lower() in text.lower():
                    self._append(values, field, item)
                    evidence[field].append(f"llm_verified:{item_text}")
                else:
                    inferred.append(
                        InferredMetadata(
                            field=field,
                            value=item_text,
                            confidence=0.2,
                            reason=(
                                "LLM output has no source-text evidence; "
                                "not used for exact filtering"
                            ),
                        )
                    )
        return inferred
