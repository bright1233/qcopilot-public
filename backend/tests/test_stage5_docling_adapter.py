from dataclasses import dataclass

from app.rag.parsers.base import ParserInput
from app.rag.parsers.docling_adapter import DoclingParser


@dataclass
class FakeProv:
    page_no: int
    bbox: object | None = None


@dataclass
class FakeItem:
    label: str
    text: str
    self_ref: str
    prov: list[FakeProv]
    data: dict | None = None


class FakeDoc:
    pages = {1: object(), 2: object()}

    def iterate_items(self):
        return iter(
            [
                (FakeItem("section_header", "第四章 矿体地质", "h1", [FakeProv(1)]), 1),
                (
                    FakeItem(
                        "text",
                        "Ⅰ号矿体受NE35°断裂控制。",
                        "p1",
                        [FakeProv(1)],
                    ),
                    2,
                ),
                (
                    FakeItem(
                        "table",
                        "平均品位",
                        "t1",
                        [FakeProv(2)],
                        data={"headers": ["矿体", "Au(g/t)"], "rows": [["Ⅰ", 3.2]]},
                    ),
                    2,
                ),
            ]
        )


class FakeResult:
    document = FakeDoc()


class FakeConverter:
    def __init__(self):
        self.received = None

    def convert(self, source):
        self.received = source
        return FakeResult()


def test_docling_adapter_maps_items_to_qcopilot_ir() -> None:
    converter = FakeConverter()
    parser = DoclingParser(converter=converter)
    source = ParserInput(
        document_id="doc-1",
        title="详查报告",
        file_name="report.pdf",
        file_type="pdf",
        content=b"pdf bytes",
    )

    parsed = parser.parse(source)

    assert parsed.page_count == 2
    assert parsed.parser_info.parser_type == "docling"
    assert parsed.elements[1].heading_path == ["第四章 矿体地质"]
    assert parsed.elements[1].text == "Ⅰ号矿体受NE35°断裂控制。"
    assert parsed.elements[2].element_type == "table"
    assert parsed.elements[2].table_json == {
        "headers": ["矿体", "Au(g/t)"],
        "rows": [["Ⅰ", 3.2]],
    }
    assert [page.page_number for page in parsed.pages] == [1, 2]


def test_docling_parser_declares_supported_formats() -> None:
    parser = DoclingParser(converter=FakeConverter())
    assert parser.can_parse(
        ParserInput(document_id="1", file_name="a.docx", file_type="docx", content=b"x")
    )
    assert not parser.can_parse(
        ParserInput(document_id="1", file_name="a.xlsx", file_type="xlsx", content=b"x")
    )
