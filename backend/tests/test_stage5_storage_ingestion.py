from datetime import UTC, datetime

import pytest
from sqlalchemy import delete

from app.core.config import settings
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
)
from app.db.session import build_engine
from app.rag.embedding.gateway import EmbeddingConfig, EmbeddingGateway
from app.rag.ingestion.pipeline import IngestionConfig, KnowledgeIngestionPipeline
from app.rag.parsers.base import ParserInput
from app.rag.parsers.router import ParserAnalysis, ParserDecision, ParserExecution
from app.rag.schemas import DocumentElement, ParsedDocument, ParsedPage, ParserInfo
from app.rag.storage import FileSecurityError, MemoryFileStorage, UploadValidator


def test_upload_validator_rejects_traversal_and_bad_mime() -> None:
    validator = UploadValidator(max_file_size_bytes=10)
    with pytest.raises(FileSecurityError):
        validator.validate("../report.pdf", "application/pdf", b"x")
    with pytest.raises(FileSecurityError):
        validator.validate("report.pdf", "text/plain", b"x")
    with pytest.raises(FileSecurityError):
        validator.validate("report.pdf", "application/pdf", b"01234567890")


def test_memory_storage_uses_file_id_only() -> None:
    storage = MemoryFileStorage()
    storage.put("file-1", b"content")
    assert storage.get("file-1") == b"content"


class _FakeParserRouter:
    def parse(self, source: ParserInput) -> ParserExecution:
        element = DocumentElement(
            element_id="p1",
            element_type="paragraph",
            text="金矿蚀变带位于断裂构造附近，样品 Au 品位达到 3.2 g/t，建议继续开展工程验证。",
            page_start=1,
        )
        document = ParsedDocument(
            document_id=source.document_id,
            title=source.title,
            file_type=source.file_type,
            page_count=1,
            pages=[ParsedPage(page_number=1, element_ids=["p1"], text=element.text)],
            elements=[element],
            parser_info=ParserInfo(
                parser_type="fake", parser_version="test", parse_quality=1.0
            ),
        )
        decision = ParserDecision(
            primary_parser="fake",
            fallback_order=["fake"],
            reason="test fixture",
            analysis=ParserAnalysis(file_type=source.file_type, page_count=1, has_text_layer=True),
        )
        return ParserExecution(document=document, decision=decision, parser_used="fake")


@pytest.mark.asyncio
async def test_ingestion_publishes_version_and_isolates_chunks() -> None:
    engine = build_engine(settings.stage4_database_url)
    knowledge_base_id = "kb_test_stage5_ingestion"
    now = datetime.now(UTC)
    with engine.begin() as connection:
        connection.execute(
            KnowledgeBase.__table__.insert().values(
                id=knowledge_base_id,
                name="Stage5 ingestion test",
                description="",
                project_id="project_stage5_test",
                status="draft",
                created_at=now,
                updated_at=now,
            )
        )
    try:
        pipeline = KnowledgeIngestionPipeline(
            engine,
            MemoryFileStorage(),
            parser_router=_FakeParserRouter(),
            embedding=EmbeddingGateway(EmbeddingConfig()),
            config=IngestionConfig(parser_timeout_seconds=5),
        )
        result = await pipeline.ingest(
            knowledge_base_id=knowledge_base_id,
            project_id="project_stage5_test",
            file_id="file_stage5_ingestion",
            file_name="geology.md",
            mime_type="text/markdown",
            content=b"fixture",
        )
        assert result.status == "ready"
        assert result.chunk_count >= 1
        with engine.connect() as connection:
            version = connection.execute(
                KnowledgeVersion.__table__.select().where(
                    KnowledgeVersion.id == result.knowledge_version_id
                )
            ).mappings().one()
            document = connection.execute(
                KnowledgeDocument.__table__.select().where(
                    KnowledgeDocument.id == result.document_id
                )
            ).mappings().one()
            chunks = connection.execute(
                KnowledgeChunk.__table__.select().where(
                    KnowledgeChunk.knowledge_version_id == result.knowledge_version_id
                )
            ).mappings().all()
        assert version["status"] == "published"
        assert document["status"] == "ready"
        assert chunks and all(chunk["embedding_status"] == "ready" for chunk in chunks)
    finally:
        with engine.begin() as connection:
            for model in (
                KnowledgeChunk,
                KnowledgePipelineRun,
                KnowledgeDocument,
                KnowledgeVersion,
                KnowledgeBase,
            ):
                condition = (
                    model.id == knowledge_base_id
                    if model is KnowledgeBase
                    else model.knowledge_base_id == knowledge_base_id
                )
                connection.execute(delete(model.__table__).where(condition))
