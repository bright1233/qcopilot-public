"""Ingest the real Hongya scenario regulations into the existing RAG pipeline."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import KnowledgeBase, KnowledgeDocument
from app.rag.ingestion.pipeline import KnowledgeIngestionPipeline
from app.rag.storage import LocalFileStorage

PROJECT_ID = "project_hongya_geohazard"
KNOWLEDGE_BASE_ID = "kb_hongya_geohazard"
SCENARIO_ROOT = Path(__file__).resolve().parents[2] / "data" / "sichuan_hongya_geohazard_closure"
MANAGED_KNOWLEDGE_ROOT = SCENARIO_ROOT / "managed_assets" / "knowledge_files"

DOCUMENTS = (
    {
        "source_file": "raw/knowledge/geohazard_prevention_regulation_moj.pdf",
        "file_id": "hongya_regulation_moj_pdf",
        "title": "地质灾害防治条例（司法部法规库）",
        "source_url": "https://www.gov.cn/zhengce/content/2014-01/10/content_2563137.htm",
    },
    {
        "source_file": "raw/knowledge/sichuan_geohazard_prevention_regulation_2025.pdf",
        "file_id": "hongya_regulation_sichuan_pdf",
        "title": "四川省地质灾害防治条例（公开法规文本）",
        "source_url": "https://www.sc.gov.cn/",
    },
)


def _ensure_knowledge_base(engine) -> None:
    now = datetime.now(UTC)
    with Session(engine) as session:
        row = session.get(KnowledgeBase, KNOWLEDGE_BASE_ID)
        if row is None:
            session.add(
                KnowledgeBase(
                    id=KNOWLEDGE_BASE_ID,
                    name="洪雅县地质灾害法规与防治知识库",
                    description="洪雅县真实项目闭环使用的法规与防灾公开资料。",
                    scope_type="project",
                    project_id=PROJECT_ID,
                    owner_id="user_admin",
                    status="draft",
                    embedding_provider=settings.embedding_provider,
                    embedding_model=settings.embedding_model,
                    embedding_dimension=settings.embedding_dimension,
                    embedding_version=settings.embedding_version,
                    rerank_provider=settings.rerank_provider,
                    rerank_model=settings.rerank_model,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()


def _annotate_sources(engine) -> None:
    source_by_file = {item["file_id"]: item for item in DOCUMENTS}
    with Session(engine) as session:
        rows = list(
            session.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.knowledge_base_id == KNOWLEDGE_BASE_ID
                )
            )
        )
        for row in rows:
            source = source_by_file.get(row.file_id)
            if source is None:
                continue
            row.metadata_json = {
                **(row.metadata_json or {}),
                "source_url": source["source_url"],
                "source_file": source["source_file"],
                "project_id": PROJECT_ID,
            }
        session.commit()


async def _ingest(engine) -> list[dict[str, object]]:
    pipeline = KnowledgeIngestionPipeline(engine, LocalFileStorage(MANAGED_KNOWLEDGE_ROOT))
    results: list[dict[str, object]] = []
    for item in DOCUMENTS:
        path = SCENARIO_ROOT / item["source_file"]
        result = await pipeline.ingest(
            knowledge_base_id=KNOWLEDGE_BASE_ID,
            project_id=PROJECT_ID,
            file_id=item["file_id"],
            file_name=path.name,
            mime_type="application/pdf",
            content=path.read_bytes(),
            title=item["title"],
            duplicate_policy="skip",
        )
        results.append(result.model_dump(mode="json"))
    _annotate_sources(engine)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=settings.stage4_database_url)
    args = parser.parse_args()
    engine = create_engine(args.database_url, pool_pre_ping=True)
    _ensure_knowledge_base(engine)
    results = asyncio.run(_ingest(engine))
    with Session(engine) as session:
        documents = list(
            session.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.knowledge_base_id == KNOWLEDGE_BASE_ID
                )
            )
        )
    print(
        json.dumps(
            {
                "knowledge_base_id": KNOWLEDGE_BASE_ID,
                "project_id": PROJECT_ID,
                "results": results,
                "documents": [
                    {
                        "id": row.id,
                        "file_name": row.file_name,
                        "status": row.status,
                        "page_count": row.page_count,
                        "chunk_count": row.metadata_json.get("chunk_count", 0),
                    }
                    for row in documents
                ],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
