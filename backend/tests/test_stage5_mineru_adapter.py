import json

import pytest

from app.rag.parsers.base import ParserInput
from app.rag.parsers.mineru_adapter import MineruParser


def test_mineru_json_maps_zero_based_pages_and_tables() -> None:
    payload = {
        "pdf_info": [
            {
                "page_idx": 0,
                "para_blocks": [
                    {"type": "text", "text": "ZK101 揭露黄铁矿化。", "bbox": [0, 0, 10, 10]},
                ],
            },
            {
                "page_idx": 1,
                "para_blocks": [
                    {"type": "title", "text": "第四章 矿体地质", "level": 1},
                    {
                        "type": "table",
                        "text": "Ⅰ号矿体平均品位 3.2 g/t",
                        "table_body": {"headers": ["矿体", "Au"], "rows": [["Ⅰ", 3.2]]},
                    },
                ],
            },
        ]
    }
    source = ParserInput(
        document_id="doc-1",
        title="矿区报告",
        file_name="report.json",
        file_type="json",
        content=json.dumps(payload, ensure_ascii=False).encode(),
    )

    parsed = MineruParser().parse(source)

    assert parsed.page_count == 2
    assert parsed.pages[0].page_number == 1
    assert parsed.elements[0].text == "ZK101 揭露黄铁矿化。"
    assert parsed.elements[-1].table_json == {
        "headers": ["矿体", "Au"],
        "rows": [["Ⅰ", 3.2]],
    }


def test_mineru_markdown_preserves_exact_identifiers_and_page_markers() -> None:
    markdown = """<!-- page: 1 -->
# 第四章 矿体地质
ZK101 与 F12 断裂关系密切，地层为 J3l。

<!-- page: 2 -->
| 矿体 | Au(g/t) |
| --- | --- |
| Ⅰ | 3.2 |
"""
    source = ParserInput(
        document_id="doc-2",
        file_name="report.md",
        file_type="md",
        content=markdown.encode(),
    )

    parsed = MineruParser().parse(source)

    assert parsed.page_count == 2
    assert "ZK101" in parsed.pages[0].text
    assert "J3l" in parsed.pages[0].text
    assert parsed.elements[-1].element_type == "table"
    assert parsed.elements[-1].page_start == 2


def test_mineru_raw_pdf_requires_explicit_runner() -> None:
    source = ParserInput(document_id="doc-3", file_name="scan.pdf", file_type="pdf", content=b"pdf")
    with pytest.raises(RuntimeError, match="runtime"):
        MineruParser().parse(source)
