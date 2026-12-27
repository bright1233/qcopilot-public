from __future__ import annotations

import re

from app.rag.schemas import DocumentElement, ParsedDocument, ParsedSection

_CHAPTER_PATTERN = re.compile(r"^第[一二三四五六七八九十百零〇]+章(?:\s+|　+|$)")
_NUMERIC_HEADING_PATTERN = re.compile(r"^\d+(?:\.\d+){1,5}(?:\s+|　+|$)")


class StructureParser:
    """Build a stable chapter/section tree and heading paths from the IR."""

    def parse(self, document: ParsedDocument) -> ParsedDocument:
        working: list[DocumentElement] = []
        stack: list[tuple[int, str, str]] = []
        section_specs: list[tuple[str, str, int, list[str], int]] = []
        for element in document.elements:
            is_heading = element.element_type == "heading" or self._is_heading(element.text)
            if is_heading:
                level = self._heading_level(element.text)
                title = element.text.strip()
                stack = [item for item in stack if item[0] < level]
                parent_id = stack[-1][2] if stack else None
                stack.append((level, title, element.element_id))
                section_specs.append(
                    (
                        f"section-{element.element_id}",
                        title,
                        level,
                        [item[1] for item in stack],
                        element.page_start,
                    )
                )
                working.append(
                    element.model_copy(
                        update={
                            "element_type": "heading",
                            "heading_path": [item[1] for item in stack],
                            "parent_id": parent_id,
                        }
                    )
                )
                continue
            parent_id = stack[-1][2] if stack else None
            working.append(
                element.model_copy(
                    update={
                        "heading_path": [item[1] for item in stack],
                        "parent_id": parent_id,
                    }
                )
            )

        child_map: dict[str, list[str]] = {element.element_id: [] for element in working}
        for element in working:
            if element.parent_id in child_map:
                child_map[element.parent_id].append(element.element_id)
        working = [
            element.model_copy(update={"children_ids": child_map[element.element_id]})
            for element in working
        ]
        sections = self._build_sections(section_specs, working, document.page_count)
        return document.model_copy(update={"elements": working, "sections": sections}, deep=True)

    @staticmethod
    def _is_heading(text: str) -> bool:
        value = text.strip()
        return bool(_CHAPTER_PATTERN.match(value) or _NUMERIC_HEADING_PATTERN.match(value))

    @staticmethod
    def _heading_level(text: str) -> int:
        value = text.strip()
        if _CHAPTER_PATTERN.match(value):
            return 1
        match = _NUMERIC_HEADING_PATTERN.match(value)
        return len(match.group(0).strip().split(".")) if match else 1

    @staticmethod
    def _build_sections(
        specs: list[tuple[str, str, int, list[str], int]],
        elements: list[DocumentElement],
        page_count: int,
    ) -> list[ParsedSection]:
        sections: list[ParsedSection] = []
        for index, (section_id, title, level, heading_path, page_start) in enumerate(specs):
            next_page = specs[index + 1][4] - 1 if index + 1 < len(specs) else page_count
            page_end = max(page_start, next_page)
            sections.append(
                ParsedSection(
                    section_id=section_id,
                    title=title,
                    level=level,
                    heading_path=heading_path,
                    page_start=page_start,
                    page_end=page_end,
                    element_ids=[
                        element.element_id
                        for element in elements
                        if page_start <= element.page_start <= page_end
                    ],
                    parent_id=next(
                        (
                            section.section_id
                            for section in sections[::-1]
                            if section.level < level
                        ),
                        None,
                    ),
                )
            )
        child_map: dict[str, list[str]] = {section.section_id: [] for section in sections}
        for section in sections:
            if section.parent_id in child_map:
                child_map[section.parent_id].append(section.section_id)
        return [
            section.model_copy(update={"children_ids": child_map[section.section_id]})
            for section in sections
        ]
