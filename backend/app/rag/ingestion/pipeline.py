from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
)
from app.rag.chunking import ChunkConfig, ChunkingEngine
from app.rag.cleaner import DocumentCleaner
from app.rag.embedding.gateway import EmbeddingConfig, EmbeddingGateway
from app.rag.metadata import GeologyMetadataExtractor
from app.rag.parsers.base import ParserInput
from app.rag.parsers.docling_adapter import DoclingParser
from app.rag.parsers.mineru_adapter import MineruParser
from app.rag.parsers.pymupdf_adapter import PyMuPDFParser
from app.rag.parsers.router import ParserRouter
from app.rag.retrieval.lexical import LexicalRetriever
from app.rag.storage import FileStorage, UploadValidator
from app.rag.structure import StructureParser


class IngestionConfig(BaseModel):
    parser_timeout_seconds: float = Field(default=300, gt=0)
    duplicate_policy: str = "skip"
    pipeline_version: str = "v1"
    parser_version: str = "v1"
    chunk_version: str = "v1"
    metadata_version: str = "v1"
    embedding_version: str = "v1"
    index_version: str = "v1"


class IngestionResult(BaseModel):
    document_id: str
    knowledge_base_id: str
    knowledge_version_id: str | None = None
    pipeline_run_id: str | None = None
    status: str
    parser_used: str | None = None
    fallback_count: int = 0
    chunk_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class PreparedIngestion:
    """Durable identifiers created before a background worker is dispatched.

    Keeping the document/version/run rows before publishing the Celery message
    means the UI can immediately poll a durable run even when the worker has
    not started yet.  The existing synchronous ``ingest`` path uses the same
    preparation step, so both execution modes share duplicate and version
    semantics.
    """

    knowledge_base_id: str
    project_id: str
    document_id: str
    version_id: str
    run_id: str
    version: str
    file_id: str
    file_name: str
    extension: str
    mime_type: str | None
    file_size: int
    file_hash: str
    title: str
    content: bytes
    pipeline_definition: dict[str, object] | None
    review_before_index: bool


PipelineEvent = Callable[[str, dict], Awaitable[None] | None]


class KnowledgeIngestionPipeline:
    def __init__(
        self,
        engine: Engine,
        storage: FileStorage,
        *,
        parser_router: ParserRouter | None = None,
        embedding: EmbeddingGateway | None = None,
        config: IngestionConfig | None = None,
        chunk_config: ChunkConfig | None = None,
        validator: UploadValidator | None = None,
        event_sink: PipelineEvent | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.engine = engine
        self.storage = storage
        self.parser_router = parser_router or ParserRouter(
            [DoclingParser(), MineruParser(), PyMuPDFParser()]
        )
        self.embedding = embedding or EmbeddingGateway(
            EmbeddingConfig.from_settings(self.settings)
        )
        self.config = config or IngestionConfig()
        self.chunking = ChunkingEngine(chunk_config)
        self.cleaner = DocumentCleaner()
        self.structure = StructureParser()
        self.metadata = GeologyMetadataExtractor()
        self.validator = validator or UploadValidator()
        self.event_sink = event_sink

    def _chunking_for_definition(self, definition: dict[str, object] | None) -> ChunkingEngine:
        """Build the chunker from the saved visual Pipeline definition.

        The legacy `chunk_config` remains the fallback, while a configured
        `chunk.text` node is authoritative for new runs.  This keeps preview,
        review and production ingestion on the same parameter contract.
        """
        if not definition:
            return self.chunking
        for node in definition.get("nodes", []) if isinstance(definition, dict) else []:
            if not isinstance(node, dict) or node.get("type") != "chunk.text":
                continue
            config = node.get("config") if isinstance(node.get("config"), dict) else {}
            try:
                return ChunkingEngine(
                    ChunkConfig(
                        max_tokens=int(config.get("max_tokens", 512)),
                        overlap=int(config.get("overlap_tokens", config.get("overlap", 64))),
                        min_tokens=int(config.get("min_tokens", 40)),
                    )
                )
            except (TypeError, ValueError):
                # API validation normally catches this; retain a safe fallback
                # for old drafts that predate the visual schema.
                return self.chunking
        return self.chunking

    async def ingest(
        self,
        *,
        knowledge_base_id: str,
        project_id: str,
        file_id: str,
        file_name: str,
        mime_type: str | None,
        content: bytes,
        title: str | None = None,
        duplicate_policy: str | None = None,
        review_before_index: bool = False,
        pipeline_definition: dict[str, object] | None = None,
    ) -> IngestionResult:
        prepared = self.prepare_ingestion(
            knowledge_base_id=knowledge_base_id,
            project_id=project_id,
            file_id=file_id,
            file_name=file_name,
            mime_type=mime_type,
            content=content,
            title=title,
            duplicate_policy=duplicate_policy,
            review_before_index=review_before_index,
            pipeline_definition=pipeline_definition,
        )
        if isinstance(prepared, IngestionResult):
            return prepared
        return await self.execute_prepared(prepared)

    def prepare_ingestion(
        self,
        *,
        knowledge_base_id: str,
        project_id: str,
        file_id: str,
        file_name: str,
        mime_type: str | None,
        content: bytes,
        title: str | None = None,
        duplicate_policy: str | None = None,
        review_before_index: bool = False,
        pipeline_definition: dict[str, object] | None = None,
    ) -> PreparedIngestion | IngestionResult:
        """Validate and persist the durable run envelope before queueing.

        ``IngestionResult`` is returned only for duplicate ``skip`` requests;
        all new work returns a ``PreparedIngestion`` that can be handed to a
        local executor or a Celery worker.
        """
        extension = self.validator.validate(file_name, mime_type, content)
        file_hash = self.validator.file_hash(content)
        self.storage.put(file_id, content)
        policy = duplicate_policy or self.config.duplicate_policy
        existing = self._find_duplicate(knowledge_base_id, file_hash)
        if existing and policy == "skip":
            return IngestionResult(
                document_id=existing.id,
                knowledge_base_id=knowledge_base_id,
                status="skipped",
            )
        if policy not in {"skip", "replace", "new_version"}:
            raise ValueError("duplicate_policy must be skip, replace, or new_version")

        document_id = f"doc_{uuid4().hex[:16]}"
        version_id = f"ver_{uuid4().hex[:16]}"
        run_id = f"run_{uuid4().hex[:16]}"
        version = self._next_version(knowledge_base_id)
        now = datetime.now(UTC)
        self._create_records(
            knowledge_base_id,
            project_id,
            document_id,
            version_id,
            run_id,
            version,
            file_id,
            file_name,
            extension,
            mime_type,
            len(content),
            file_hash,
            title or file_name,
            now,
        )
        if existing and policy == "replace":
            self._disable_document(existing.id)
        return PreparedIngestion(
            knowledge_base_id=knowledge_base_id,
            project_id=project_id,
            document_id=document_id,
            version_id=version_id,
            run_id=run_id,
            version=version,
            file_id=file_id,
            file_name=file_name,
            extension=extension,
            mime_type=mime_type,
            file_size=len(content),
            file_hash=file_hash,
            title=title or file_name,
            content=content,
            pipeline_definition=pipeline_definition,
            review_before_index=review_before_index,
        )

    async def execute_prepared(self, prepared: PreparedIngestion) -> IngestionResult:
        """Run a previously prepared document in-process or in a worker."""
        knowledge_base_id = prepared.knowledge_base_id
        project_id = prepared.project_id
        document_id = prepared.document_id
        version_id = prepared.version_id
        run_id = prepared.run_id
        version = prepared.version
        content = prepared.content
        file_name = prepared.file_name
        extension = prepared.extension
        mime_type = prepared.mime_type
        title = prepared.title
        pipeline_definition = prepared.pipeline_definition
        review_before_index = prepared.review_before_index
        now = datetime.now(UTC)
        with sessionmaker(bind=self.engine)() as session:
            run = session.get(KnowledgePipelineRun, run_id)
            if run is None:
                raise ValueError(f"knowledge pipeline run not found: {run_id}")
            if run.status == "completed":
                return IngestionResult(
                    document_id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    knowledge_version_id=version_id,
                    pipeline_run_id=run_id,
                    status="ready",
                )
            if run.status in {"failed", "cancelled"}:
                return IngestionResult(
                    document_id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    knowledge_version_id=version_id,
                    pipeline_run_id=run_id,
                    status=run.status,
                    error=run.error_message,
                )
            run.status = "running"
            run.current_stage = "source"
            run.progress = max(float(run.progress or 0), 1)
            run.updated_at = now
            session.commit()
        await self._emit("knowledge.ingest.started", {"document_id": document_id})
        try:
            parsed = await asyncio.wait_for(
                asyncio.to_thread(
                    self.parser_router.parse,
                    ParserInput(
                        document_id=document_id,
                        title=title or file_name,
                        file_name=file_name,
                        file_type=extension,
                        mime_type=mime_type,
                        content=content,
                    ),
                ),
                timeout=self.config.parser_timeout_seconds,
            )
            document = self.cleaner.clean(parsed.document)
            document = self.structure.parse(document)
            extracted = self.metadata.extract(document)
            document_metadata = {
                "project_id": project_id,
                **extracted.metadata.model_dump(mode="json"),
            }
            chunks = self._chunking_for_definition(pipeline_definition).build(
                document,
                knowledge_base_id=knowledge_base_id,
                knowledge_version_id=version_id,
            )
            for chunk in chunks:
                chunk.metadata_json = {**document_metadata, **chunk.metadata_json}
            await self._emit("knowledge.chunk.progress", {"count": len(chunks)})
            if review_before_index:
                self._persist_chunks_for_review(
                    document_id,
                    version_id,
                    run_id,
                    document,
                    extracted.metadata.model_dump(mode="json"),
                    chunks,
                    now,
                )
                await self._emit(
                    "knowledge.chunk.review_required",
                    {"document_id": document_id, "count": len(chunks)},
                )
                return IngestionResult(
                    document_id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    knowledge_version_id=version_id,
                    pipeline_run_id=run_id,
                    status="waiting_review",
                    parser_used=parsed.parser_used,
                    fallback_count=document.parser_info.fallback_count,
                    chunk_count=len(chunks),
                    warnings=document.parser_info.warnings,
                )
            vectors = await self.embedding.embed_documents(
                [chunk.contextualized_content for chunk in chunks]
            )
            self._persist_parsed(
                document_id,
                version_id,
                run_id,
                document,
                extracted.metadata.model_dump(mode="json"),
                chunks,
                vectors,
                now,
            )
            await self._emit("knowledge.embedding.progress", {"count": len(vectors)})
            chunk_ids = [chunk.id for chunk in chunks]
            LexicalRetriever(self.engine).refresh(chunk_ids=chunk_ids)
            self._publish(knowledge_base_id, version_id, version, document_id, run_id, now)
            await self._emit("knowledge.publish.completed", {"version": version})
            return IngestionResult(
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                knowledge_version_id=version_id,
                pipeline_run_id=run_id,
                status="ready",
                parser_used=parsed.parser_used,
                fallback_count=document.parser_info.fallback_count,
                chunk_count=len(chunks),
                warnings=document.parser_info.warnings,
            )
        except Exception as exc:  # noqa: BLE001 - pipeline records failure state
            self._fail(document_id, version_id, run_id, str(exc), now)
            await self._emit("knowledge.ingest.failed", {"document_id": document_id})
            return IngestionResult(
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                knowledge_version_id=version_id,
                pipeline_run_id=run_id,
                status="failed",
                error=str(exc),
            )

    async def continue_after_review(
        self, *, knowledge_base_id: str, document_id: str
    ) -> IngestionResult:
        """Continue a paused run using the current, human-reviewed chunks.

        The method is idempotent for already published runs and refuses to
        index chunks belonging to another knowledge base/document pair.
        """
        now = datetime.now(UTC)
        with sessionmaker(bind=self.engine)() as session:
            document = session.scalar(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.id == document_id,
                    KnowledgeDocument.knowledge_base_id == knowledge_base_id,
                )
            )
            run = session.scalar(
                select(KnowledgePipelineRun)
                .where(
                    KnowledgePipelineRun.document_id == document_id,
                    KnowledgePipelineRun.knowledge_base_id == knowledge_base_id,
                )
                .order_by(KnowledgePipelineRun.started_at.desc())
            )
            if document is None or run is None:
                raise ValueError("review run not found")
            if run.status not in {"waiting_review", "completed"}:
                raise ValueError(f"document is not waiting for review: {run.status}")
            chunks = list(
                session.scalars(
                    select(KnowledgeChunk)
                    .where(
                        KnowledgeChunk.document_id == document_id,
                        KnowledgeChunk.knowledge_base_id == knowledge_base_id,
                        KnowledgeChunk.knowledge_version_id == run.knowledge_version_id,
                        KnowledgeChunk.enabled.is_(True),
                    )
                    .order_by(KnowledgeChunk.position)
                ).all()
            )
            if not chunks or any(not (chunk.content or "").strip() for chunk in chunks):
                raise ValueError("at least one non-empty enabled chunk is required")
            run_id = run.id
            run_version_id = run.knowledge_version_id
            chunk_ids = [chunk.id for chunk in chunks]
            chunk_contents = [chunk.contextualized_content or chunk.content for chunk in chunks]
            chunk_tokens = [chunk.token_count for chunk in chunks]
            run.status = "running"
            run.current_stage = "embedding"
            run.progress = 70
            run.updated_at = now
            document.status = "indexing"
            document.display_status = "indexing"
            document.updated_at = now
            session.commit()
            version = session.get(KnowledgeVersion, run_version_id) if run_version_id else None
            version_name = version.version if version else None

        try:
            vectors = await self.embedding.embed_documents(
                chunk_contents
            )
            self._persist_review_embeddings(
                document_id, run_id, chunk_ids, chunk_tokens, vectors, now
            )
            LexicalRetriever(self.engine).refresh(chunk_ids=chunk_ids)
            self._publish(
                knowledge_base_id,
                run_version_id,
                version_name or "v1",
                document_id,
                run_id,
                now,
            )
            await self._emit(
                "knowledge.publish.completed",
                {"document_id": document_id, "version": version_name},
            )
            return IngestionResult(
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                knowledge_version_id=run_version_id,
                pipeline_run_id=run_id,
                status="ready",
                chunk_count=len(chunk_ids),
            )
        except Exception as exc:  # noqa: BLE001 - persist failed state
            self._fail(document_id, run_version_id, run_id, str(exc), now)
            await self._emit("knowledge.ingest.failed", {"document_id": document_id})
            return IngestionResult(
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                knowledge_version_id=run_version_id,
                pipeline_run_id=run_id,
                status="failed",
                error=str(exc),
            )

    def _find_duplicate(self, knowledge_base_id: str, file_hash: str) -> KnowledgeDocument | None:
        with sessionmaker(bind=self.engine)() as session:
            return session.scalar(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.knowledge_base_id == knowledge_base_id,
                    KnowledgeDocument.file_hash == file_hash,
                    KnowledgeDocument.status != "disabled",
                )
                .order_by(KnowledgeDocument.created_at.desc())
            )

    def _next_version(self, knowledge_base_id: str) -> str:
        with sessionmaker(bind=self.engine)() as session:
            count = session.scalar(
                select(func.count(KnowledgeVersion.id)).where(
                    KnowledgeVersion.knowledge_base_id == knowledge_base_id
                )
            )
            return f"v{int(count or 0) + 1}"

    def _create_records(
        self,
        knowledge_base_id: str,
        project_id: str,
        document_id: str,
        version_id: str,
        run_id: str,
        version: str,
        file_id: str,
        file_name: str,
        extension: str,
        mime_type: str | None,
        file_size: int,
        file_hash: str,
        title: str,
        now: datetime,
    ) -> None:
        with sessionmaker(bind=self.engine)() as session:
            session.add(
                KnowledgeVersion(
                    id=version_id,
                    knowledge_base_id=knowledge_base_id,
                    version=version,
                    status="building",
                    pipeline_version=self.config.pipeline_version,
                    parser_version=self.config.parser_version,
                    chunk_version=self.config.chunk_version,
                    metadata_version=self.config.metadata_version,
                    embedding_version=self.embedding.space.version,
                    index_version=self.config.index_version,
                    created_at=now,
                )
            )
            session.add(
                KnowledgeDocument(
                    id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    project_id=project_id,
                    file_id=file_id,
                    file_name=file_name,
                    file_type=extension,
                    mime_type=mime_type,
                    file_size=file_size,
                    file_hash=file_hash,
                    title=title,
                    language="zh-CN",
                    batch_id=run_id,
                    data_source_type="file",
                    status="uploaded",
                    display_status="uploaded",
                    processing_started_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.flush()
            session.add(
                KnowledgePipelineRun(
                    id=run_id,
                    knowledge_base_id=knowledge_base_id,
                    document_id=document_id,
                    knowledge_version_id=version_id,
                    pipeline_version=self.config.pipeline_version,
                    status="running",
                    current_stage="source",
                    started_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()

    def mark_queued(
        self,
        prepared: PreparedIngestion,
        *,
        task_id: str | None = None,
    ) -> None:
        """Mark a prepared run as queued and persist its execution snapshot."""
        with sessionmaker(bind=self.engine)() as session:
            run = session.get(KnowledgePipelineRun, prepared.run_id)
            if run is None:
                raise ValueError(f"knowledge pipeline run not found: {prepared.run_id}")
            run.status = "queued"
            run.current_stage = "source"
            run.progress = 0
            run.parameters_json = {
                "file_id": prepared.file_id,
                "file_name": prepared.file_name,
                "mime_type": prepared.mime_type,
                "title": prepared.title,
                "review_before_index": prepared.review_before_index,
                "pipeline_definition": prepared.pipeline_definition or {},
                "task_id": task_id,
            }
            run.updated_at = datetime.now(UTC)
            document = session.get(KnowledgeDocument, prepared.document_id)
            if document:
                document.status = "queued"
                document.display_status = "queued"
                document.updated_at = datetime.now(UTC)
            session.commit()

    def mark_dispatch_failed(self, run_id: str, message: str) -> None:
        """Persist a queue failure without deleting the source or candidate version."""
        now = datetime.now(UTC)
        with sessionmaker(bind=self.engine)() as session:
            run = session.get(KnowledgePipelineRun, run_id)
            if run:
                run.status = "failed"
                run.current_stage = "queue"
                run.error_code = "queue_unavailable"
                run.error_message = message
                run.completed_at = now
                run.updated_at = now
            document = session.get(KnowledgeDocument, run.document_id) if run else None
            if document:
                document.status = "failed"
                document.display_status = "failed"
                document.error_code = "queue_unavailable"
                document.error_message = message
                document.updated_at = now
            version = session.get(KnowledgeVersion, run.knowledge_version_id) if run else None
            if version:
                version.status = "failed"
            session.commit()

    def set_task_id(self, run_id: str, task_id: str) -> None:
        """Attach the broker task id without changing a running/completed state."""
        with sessionmaker(bind=self.engine)() as session:
            run = session.get(KnowledgePipelineRun, run_id)
            if run is None:
                raise ValueError(f"knowledge pipeline run not found: {run_id}")
            parameters = dict(run.parameters_json or {})
            parameters["task_id"] = task_id
            run.parameters_json = parameters
            run.updated_at = datetime.now(UTC)
            session.commit()

    def _disable_document(self, document_id: str) -> None:
        with sessionmaker(bind=self.engine)() as session:
            document = session.get(KnowledgeDocument, document_id)
            if document:
                document.status = "disabled"
                document.updated_at = datetime.now(UTC)
                session.commit()

    def _persist_parsed(
        self, document_id, version_id, run_id, document, metadata, chunks, vectors, now
    ):
        with sessionmaker(bind=self.engine)() as session:
            base = session.get(KnowledgeBase, chunks[0].knowledge_base_id) if chunks else None
            if base:
                base.status = "building"
                base.updated_at = now
            row = session.get(KnowledgeDocument, document_id)
            if row:
                row.status = "indexing"
                row.parser_type = document.parser_info.parser_type
                row.parser_version = document.parser_info.parser_version
                row.pipeline_version = self.config.pipeline_version
                row.page_count = document.page_count
                row.metadata_json = metadata
                row.updated_at = now
            if row:
                row.word_count = sum(len(element.text) for element in document.elements)
                row.token_count = sum(chunk.token_count for chunk in chunks)
                row.display_status = "indexing"
                row.parsing_completed_at = now
                row.cleaning_completed_at = now
                row.splitting_completed_at = now
            for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True), start=1):
                session.add(
                    KnowledgeChunk(
                        id=chunk.id,
                        knowledge_base_id=chunk.knowledge_base_id,
                        document_id=chunk.document_id,
                        knowledge_version_id=chunk.knowledge_version_id,
                        parent_chunk_id=chunk.parent_chunk_id,
                        position=position,
                        chunk_type=chunk.chunk_type,
                        content=chunk.content,
                        contextualized_content=chunk.contextualized_content,
                        token_count=chunk.token_count,
                        heading_path=chunk.heading_path,
                        page_start=chunk.page_start,
                        page_end=chunk.page_end,
                        source_element_ids=chunk.source_element_ids,
                        metadata_json=chunk.metadata_json,
                        embedding_status="ready",
                        fts_status="pending",
                        embedding_version=self.embedding.space.version,
                        **self._embedding_column_value(vector),
                        embedded_at=now,
                        content_hash=chunk.content_hash,
                        created_at=now,
                        updated_at=now,
                    )
                )
            run = session.get(KnowledgePipelineRun, run_id)
            if run:
                run.current_stage = "index"
                run.progress = 90
                run.metrics_json = {
                    "chunk_count": len(chunks),
                    "embedding_tokens": sum(chunk.token_count for chunk in chunks),
                }
                run.updated_at = now
            session.commit()

    def _persist_chunks_for_review(
        self, document_id, version_id, run_id, document, metadata, chunks, now
    ) -> None:
        """Persist parser output without vectors and pause at the review gate."""
        with sessionmaker(bind=self.engine)() as session:
            base = session.get(KnowledgeBase, chunks[0].knowledge_base_id) if chunks else None
            if base:
                base.status = "building"
                base.updated_at = now
            row = session.get(KnowledgeDocument, document_id)
            if row:
                row.status = "waiting_review"
                row.display_status = "waiting_review"
                row.parser_type = document.parser_info.parser_type
                row.parser_version = document.parser_info.parser_version
                row.pipeline_version = self.config.pipeline_version
                row.page_count = document.page_count
                row.word_count = sum(len(element.text) for element in document.elements)
                row.token_count = sum(chunk.token_count for chunk in chunks)
                row.metadata_json = metadata
                row.parsing_completed_at = now
                row.cleaning_completed_at = now
                row.splitting_completed_at = now
                row.updated_at = now
            for position, chunk in enumerate(chunks, start=1):
                session.add(
                    KnowledgeChunk(
                        id=chunk.id,
                        knowledge_base_id=chunk.knowledge_base_id,
                        document_id=chunk.document_id,
                        knowledge_version_id=chunk.knowledge_version_id,
                        parent_chunk_id=chunk.parent_chunk_id,
                        position=position,
                        chunk_type=chunk.chunk_type,
                        content=chunk.content,
                        contextualized_content=chunk.contextualized_content,
                        token_count=chunk.token_count,
                        heading_path=chunk.heading_path,
                        page_start=chunk.page_start,
                        page_end=chunk.page_end,
                        source_element_ids=chunk.source_element_ids,
                        metadata_json=chunk.metadata_json,
                        embedding_status="pending",
                        fts_status="pending",
                        content_hash=chunk.content_hash,
                        created_at=now,
                        updated_at=now,
                    )
                )
            version = session.get(KnowledgeVersion, version_id)
            if version:
                version.status = "review"
            run = session.get(KnowledgePipelineRun, run_id)
            if run:
                run.status = "waiting_review"
                run.current_stage = "chunk"
                run.progress = 65
                run.metrics_json = {"chunk_count": len(chunks)}
                run.updated_at = now
            session.commit()

    def _persist_review_embeddings(
        self, document_id, run_id, chunk_ids, chunk_tokens, vectors, now
    ) -> None:
        with sessionmaker(bind=self.engine)() as session:
            for chunk_id, vector in zip(chunk_ids, vectors, strict=True):
                row = session.get(KnowledgeChunk, chunk_id)
                if row is None or row.document_id != document_id:
                    raise ValueError("review chunk no longer exists")
                row.embedding_status = "ready"
                row.fts_status = "pending"
                row.embedding_version = self.embedding.space.version
                row.embedded_at = now
                row.updated_at = now
                row.content_hash = hashlib.sha256((row.content or "").encode("utf-8")).hexdigest()
                values = self._embedding_column_value(vector)
                row.embedding = values["embedding"]
                row.embedding_v2 = values["embedding_v2"]
            run = session.get(KnowledgePipelineRun, run_id)
            if run:
                run.current_stage = "index"
                run.progress = 90
                run.metrics_json = {
                    "chunk_count": len(chunk_ids),
                    "embedding_tokens": sum(chunk_tokens),
                }
                run.updated_at = now
            session.commit()

    def _embedding_column_value(self, vector: list[float]) -> dict[str, list[float] | None]:
        if self.embedding.config.storage_column == "embedding":
            return {"embedding": vector, "embedding_v2": None}
        if self.embedding.config.storage_column == "embedding_v2":
            return {"embedding": None, "embedding_v2": vector}
        raise ValueError(
            f"unsupported embedding storage column: {self.embedding.config.storage_column}"
        )

    def _publish(self, knowledge_base_id, version_id, version, document_id, run_id, now):
        with sessionmaker(bind=self.engine)() as session:
            kb = session.get(KnowledgeBase, knowledge_base_id)
            version_row = session.get(KnowledgeVersion, version_id)
            document = session.get(KnowledgeDocument, document_id)
            run = session.get(KnowledgePipelineRun, run_id)
            if kb and version_row:
                kb.status = "ready"
                kb.published_version = version
                kb.embedding_provider = self.embedding.space.provider
                kb.embedding_model = self.embedding.space.model
                kb.embedding_dimension = self.embedding.space.dimension
                kb.embedding_version = self.embedding.space.version
                kb.updated_at = now
                version_row.status = "published"
                version_row.published_at = now
            if document:
                document.status = "ready"
                document.display_status = "ready"
                document.indexed_at = now
                document.completed_at = now
                if document.processing_started_at:
                    document.indexing_latency = max(
                        0.0, (now - document.processing_started_at).total_seconds()
                    )
                document.updated_at = now
            if run:
                run.status = "completed"
                run.current_stage = "publish"
                run.progress = 100
                run.completed_at = now
                run.updated_at = now
            session.commit()

    def _fail(self, document_id, version_id, run_id, message, now):
        with sessionmaker(bind=self.engine)() as session:
            document = session.get(KnowledgeDocument, document_id)
            if document:
                document.status = "failed"
                document.display_status = "failed"
                document.error_message = message
                document.updated_at = now
            version = session.get(KnowledgeVersion, version_id)
            if version:
                version.status = "failed"
            run = session.get(KnowledgePipelineRun, run_id)
            if run:
                run.status = "failed"
                run.error_message = message
                run.completed_at = now
                run.updated_at = now
            session.commit()

    async def _emit(self, event_type: str, data: dict) -> None:
        if self.event_sink:
            value = self.event_sink(event_type, data)
            if asyncio.iscoroutine(value):
                await value
