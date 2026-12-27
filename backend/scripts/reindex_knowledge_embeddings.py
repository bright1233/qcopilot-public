"""Resumably rebuild the active knowledge bases into the Qwen v2 vector space.

The command is intentionally explicit: the production environment must point
at Qwen, text-embedding-v4, 1024 dimensions, and embedding_v2 before it can
write anything. Each batch is committed independently, so an interrupted run
can be started again without discarding completed work.

Examples:
    python scripts/reindex_knowledge_embeddings.py --dry-run
    python scripts/reindex_knowledge_embeddings.py --knowledge-base-id kb_x
    python scripts/reindex_knowledge_embeddings.py --knowledge-base-id kb_x --force
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from run_windows import load_env_file  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=str(BACKEND / ".env.production"),
        help="dotenv file loaded before application settings",
    )
    parser.add_argument("--knowledge-base-id", default=None)
    parser.add_argument(
        "--database-url",
        default=None,
        help="database containing the RAG knowledge tables (defaults to STAGE4_DATABASE_URL)",
    )
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true", help="re-embed already populated v2 rows")
    parser.add_argument("--dry-run", action="store_true", help="report work without calling Qwen")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.batch_size < 1 or args.batch_size > 10:
        raise SystemExit("--batch-size must be between 1 and 10")
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be positive")
    load_env_file(args.env_file)

    from app.core.config import settings  # noqa: PLC0415
    from app.db.models import (  # noqa: PLC0415
        KnowledgeBase,
        KnowledgeChunk,
        KnowledgeIndexMetadata,
        KnowledgeVersion,
    )
    from app.rag.embedding.gateway import (  # noqa: PLC0415
        EmbeddingConfig,
        EmbeddingGateway,
    )

    embedding = EmbeddingGateway(EmbeddingConfig.from_settings())
    if (
        embedding.config.provider != "qwen"
        or embedding.config.model != "text-embedding-v4"
        or embedding.config.dimension != 1024
        or embedding.config.storage_column != "embedding_v2"
        or embedding.config.version != "v2"
    ):
        raise SystemExit(
            "refusing to reindex: configure Qwen text-embedding-v4, 1024 dimensions, "
            "embedding_v2, and version v2 first"
        )

    engine = create_engine(args.database_url or settings.stage4_database_url)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_factory() as session:
        embedding_text = func.coalesce(
            func.nullif(KnowledgeChunk.contextualized_content, ""),
            KnowledgeChunk.content,
        ).label("embedding_text")
        statement = select(
            KnowledgeChunk.id,
            KnowledgeChunk.knowledge_base_id,
            embedding_text,
        ).where(embedding_text != "")
        if args.knowledge_base_id:
            statement = statement.where(
                KnowledgeChunk.knowledge_base_id == args.knowledge_base_id
            )
        if not args.force:
            statement = statement.where(KnowledgeChunk.embedding_v2.is_(None))
        statement = statement.order_by(KnowledgeChunk.id)
        if args.limit is not None:
            statement = statement.limit(args.limit)
        work = list(session.execute(statement).all())

    if args.dry_run:
        print(f"dry-run: {len(work)} chunks selected for embedding_v2")
        return 0

    knowledge_base_ids = {str(row[1]) for row in work}
    if args.knowledge_base_id:
        knowledge_base_ids.add(args.knowledge_base_id)
    elif not knowledge_base_ids:
        with session_factory() as session:
            knowledge_base_ids = {
                str(row[0]) for row in session.execute(select(KnowledgeBase.id)).all()
            }
    processed = 0
    while work:
        batch = work[: args.batch_size]
        work = work[args.batch_size :]
        vectors = _embed_batch(embedding, [str(row[2]) for row in batch])
        now = datetime.now(UTC)
        version_ids: set[str] = set()
        with session_factory() as session:
            for (chunk_id, _, _), vector in zip(batch, vectors, strict=True):
                chunk = session.get(KnowledgeChunk, chunk_id)
                if chunk is None:
                    continue
                chunk.embedding_v2 = vector
                chunk.embedding_status = "ready"
                chunk.embedding_version = embedding.space.version
                chunk.embedded_at = now
                chunk.updated_at = now
                if chunk.knowledge_version_id:
                    version_ids.add(str(chunk.knowledge_version_id))
            for version_id in version_ids:
                version = session.get(KnowledgeVersion, version_id)
                if version:
                    version.embedding_version = embedding.space.version
            session.commit()
        processed += len(batch)
        print(f"processed={processed} remaining={len(work)}", flush=True)

    if knowledge_base_ids:
        with session_factory() as session:
            for knowledge_base_id in knowledge_base_ids:
                base = session.get(KnowledgeBase, knowledge_base_id)
                if not base:
                    continue
                base.embedding_provider = embedding.space.provider
                base.embedding_model = embedding.space.model
                base.embedding_dimension = embedding.space.dimension
                base.embedding_version = embedding.space.version
                base.updated_at = datetime.now(UTC)
                if not base.published_version:
                    continue
                version = session.scalar(
                    select(KnowledgeVersion).where(
                        KnowledgeVersion.knowledge_base_id == base.id,
                        KnowledgeVersion.version == base.published_version,
                        KnowledgeVersion.status == "published",
                    )
                )
                if not version:
                    continue
                metadata = session.scalar(
                    select(KnowledgeIndexMetadata).where(
                        KnowledgeIndexMetadata.knowledge_base_id == base.id,
                        KnowledgeIndexMetadata.knowledge_version_id == version.id,
                        KnowledgeIndexMetadata.index_kind == "embedding_v2",
                    )
                )
                if metadata is None:
                    metadata = KnowledgeIndexMetadata(
                        id=f"idx_{uuid4().hex[:16]}",
                        knowledge_base_id=base.id,
                        knowledge_version_id=version.id,
                        index_kind="embedding_v2",
                        index_name="ix_knowledge_chunks_embedding_v2_hnsw",
                        dimension=embedding.space.dimension,
                        metric="cosine",
                        index_type="hnsw",
                        status="ready",
                        parameters_json={
                            "storage_column": embedding.space.storage_column,
                            "provider": embedding.space.provider,
                            "model": embedding.space.model,
                            "version": embedding.space.version,
                        },
                        created_at=datetime.now(UTC),
                    )
                    session.add(metadata)
                else:
                    metadata.dimension = embedding.space.dimension
                    metadata.status = "ready"
                    metadata.parameters_json = {
                        "storage_column": embedding.space.storage_column,
                        "provider": embedding.space.provider,
                        "model": embedding.space.model,
                        "version": embedding.space.version,
                    }
            session.commit()
    print(f"completed: {processed} chunks written to embedding_v2", flush=True)
    return 0


async def _embed_async(embedding, texts: list[str]) -> list[list[float]]:
    return await embedding.embed_documents(texts)


def _embed_batch(embedding, texts: list[str]) -> list[list[float]]:
    import asyncio

    vectors = asyncio.run(_embed_async(embedding, texts))
    if len(vectors) != len(texts):
        raise RuntimeError("embedding provider returned an unexpected vector count")
    return vectors


if __name__ == "__main__":
    raise SystemExit(main())
