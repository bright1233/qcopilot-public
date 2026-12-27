from app.rag.chunking import ChunkConfig, ChunkingEngine
from app.rag.schemas import DocumentElement, ParsedDocument, ParsedPage, ParserInfo


def _document() -> ParsedDocument:
    elements = [
        DocumentElement(
            element_id="h1",
            element_type="heading",
            text="第四章 矿体地质",
            page_start=1,
        ),
        DocumentElement(
            element_id="p1",
            element_type="paragraph",
            text="Ⅰ号矿体受NE向断裂控制，围岩蚀变包括硅化和黄铁矿化。",
            page_start=1,
            heading_path=["第四章 矿体地质"],
        ),
        DocumentElement(
            element_id="t1",
            element_type="table",
            text="Ⅰ号矿体平均品位",
            page_start=2,
            heading_path=["第四章 矿体地质"],
            table_json={
                "table_title": "Ⅰ号矿体平均品位",
                "headers": ["矿体", "Au(g/t)"],
                "rows": [["Ⅰ", 3.2], ["Ⅱ", 1.4], ["Ⅲ", 0.8]],
                "units": "g/t",
            },
        ),
    ]
    return ParsedDocument(
        document_id="doc-1",
        title="详查报告",
        file_type="pdf",
        page_count=2,
        pages=[ParsedPage(page_number=1), ParsedPage(page_number=2)],
        elements=elements,
        parser_info=ParserInfo(parser_type="test", parser_version="v1"),
    )


def test_chunking_creates_parent_child_and_preserves_source_pages() -> None:
    chunks = ChunkingEngine(
        ChunkConfig(max_tokens=32, min_tokens=2, overlap=2, parent_max_tokens=64, table_max_rows=2)
    ).build(_document(), knowledge_base_id="kb-1", knowledge_version_id="v1")

    parents = [chunk for chunk in chunks if chunk.chunk_type == "parent_chunk"]
    children = [chunk for chunk in chunks if chunk.chunk_type == "child_chunk"]
    assert len(parents) == 1
    assert children
    assert all(chunk.parent_chunk_id == parents[0].id for chunk in children)
    assert all(chunk.knowledge_version_id == "v1" for chunk in chunks)
    assert any("NE向断裂" in chunk.content for chunk in children)
    assert any(chunk.page_start == 1 and chunk.page_end == 2 for chunk in chunks)


def test_table_chunk_repeats_header_and_preserves_table_metadata() -> None:
    chunks = ChunkingEngine(ChunkConfig(table_max_rows=2)).build(
        _document(), knowledge_base_id="kb-1"
    )
    tables = [chunk for chunk in chunks if chunk.chunk_type == "table_chunk"]
    assert len(tables) == 2
    assert all("Au(g/t)" in chunk.content for chunk in tables)
    assert tables[0].metadata_json["headers"] == ["矿体", "Au(g/t)"]
    assert tables[0].metadata_json["units"] == "g/t"
    assert tables[1].metadata_json["rows"] == [["Ⅲ", 0.8]]
    assert all(chunk.page_start == 2 for chunk in tables)


def test_figure_without_caption_is_not_indexed_but_caption_is_preserved() -> None:
    document = _document().model_copy(
        update={
            "elements": _document().elements
            + [
                DocumentElement(
                    element_id="figure-placeholder",
                    element_type="figure",
                    figure_ref="pdf-page-3-image-42",
                    page_start=3,
                    heading_path=["第四章 矿体地质"],
                ),
                DocumentElement(
                    element_id="figure-caption",
                    element_type="figure",
                    text="图 4-1 Ⅰ号矿体空间分布及断裂构造",
                    figure_ref="pdf-page-4-image-1",
                    page_start=4,
                    heading_path=["第四章 矿体地质"],
                ),
            ],
            "pages": [ParsedPage(page_number=index) for index in range(1, 5)],
            "page_count": 4,
        }
    )

    chunks = ChunkingEngine().build(document, knowledge_base_id="kb-1")
    figures = [chunk for chunk in chunks if chunk.chunk_type == "figure_caption_chunk"]
    assert len(figures) == 1
    assert figures[0].content == "图 4-1 Ⅰ号矿体空间分布及断裂构造"
    assert figures[0].metadata_json["figure_ref"] == "pdf-page-4-image-1"
