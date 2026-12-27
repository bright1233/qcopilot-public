from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ElementType = Literal[
    "heading",
    "paragraph",
    "list",
    "table",
    "figure",
    "caption",
    "formula",
    "footnote",
    "header",
    "footer",
    "page_number",
]


class BBox(BaseModel):
    model_config = ConfigDict(frozen=True)

    x0: float
    y0: float
    x1: float
    y1: float

    @model_validator(mode="after")
    def validate_order(self) -> BBox:
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError("bbox coordinates must be ordered")
        return self


class DocumentElement(BaseModel):
    """A traceable source element independent of any parser vendor format."""

    model_config = ConfigDict(extra="forbid")

    element_id: str = Field(min_length=1)
    element_type: ElementType
    text: str = ""
    page_start: int = Field(ge=1)
    page_end: int | None = Field(default=None, ge=1)
    bbox: BBox | None = None
    heading_path: list[str] = Field(default_factory=list)
    parent_id: str | None = None
    children_ids: list[str] = Field(default_factory=list)
    table_json: dict[str, Any] | None = None
    figure_ref: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def validate_page_range(self) -> DocumentElement:
        if self.page_end is not None and self.page_end < self.page_start:
            raise ValueError("page_end must be greater than or equal to page_start")
        return self


class ParsedPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)
    element_ids: list[str] = Field(default_factory=list)
    text: str = ""


class ParsedSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1)
    title: str
    level: int = Field(ge=1)
    heading_path: list[str] = Field(default_factory=list)
    page_start: int = Field(ge=1)
    page_end: int | None = Field(default=None, ge=1)
    element_ids: list[str] = Field(default_factory=list)
    parent_id: str | None = None
    children_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_page_range(self) -> ParsedSection:
        if self.page_end is not None and self.page_end < self.page_start:
            raise ValueError("page_end must be greater than or equal to page_start")
        return self


class ParserInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parser_type: str = Field(min_length=1)
    parser_version: str = Field(min_length=1)
    fallback_count: int = Field(default=0, ge=0)
    parse_quality: float | None = Field(default=None, ge=0, le=1)
    warnings: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)


class ParsedDocument(BaseModel):
    """QCopilot's parser-neutral document intermediate representation.

    Element/page references are deliberately explicit. Markdown line numbers,
    vendor block IDs, or opaque parser JSON must not be used as citation keys.
    """

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    title: str
    file_type: str
    page_count: int = Field(ge=0)
    pages: list[ParsedPage] = Field(default_factory=list)
    sections: list[ParsedSection] = Field(default_factory=list)
    elements: list[DocumentElement] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    parser_info: ParserInfo

    @model_validator(mode="after")
    def validate_page_map(self) -> ParsedDocument:
        page_numbers = {page.page_number for page in self.pages}
        if self.page_count and page_numbers != set(range(1, self.page_count + 1)):
            raise ValueError("pages must provide a contiguous 1-based page map")
        element_ids = {element.element_id for element in self.elements}
        if len(element_ids) != len(self.elements):
            raise ValueError("element_id values must be unique")
        for page in self.pages:
            if not set(page.element_ids) <= element_ids:
                raise ValueError("page element_ids must reference elements")
        for element in self.elements:
            if element.page_start > self.page_count and self.page_count:
                raise ValueError("element page_start exceeds page_count")
            if element.page_end and self.page_count and element.page_end > self.page_count:
                raise ValueError("element page_end exceeds page_count")
        return self
