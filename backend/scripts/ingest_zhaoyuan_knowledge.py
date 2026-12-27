"""Ingest the real public mineral reference used by the Zhaoyuan demo project.

This script deliberately uses the existing Stage 5 ingestion boundary.  It
does not create answer text or citation rows by hand: the parser, chunker,
embedding gateway and lexical index build the persisted knowledge records.
"""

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

PROJECT_ID = "project_zhaoyuan_gold_targeting"
KNOWLEDGE_BASE_ID = "kb_zhaoyuan_gold_targeting"
SCENARIO_ROOT = Path(__file__).resolve().parents[2] / "data" / "shandong_zhaoyuan_gold_targeting"
MANAGED_KNOWLEDGE_ROOT = SCENARIO_ROOT / "managed_assets" / "knowledge_files"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_SPECS = (
    {
        "file_id": "zhaoyuan_usgs_mineral_commodity_summaries_2026_pdf",
        "source_file": (
            PROJECT_ROOT
            / "data"
            / "raw"
            / "knowledge"
            / "usgs_mineral_commodity_summaries_2026.pdf"
        ),
        "title": "USGS Mineral Commodity Summaries 2026（黄金章节）",
        "source_url": "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026.pdf",
        "source_policy": "public_reference; not a site-specific reserve estimate",
    },
    {
        "file_id": "zhaoyuan_zhaoping_fault_gold_mineralization_2025_pdf",
        "source_file": (
            SCENARIO_ROOT
            / "raw"
            / "knowledge"
            / "zhaoping_fault_gold_mineralization_2025.pdf"
        ),
        "title": "胶东地区招平断裂带中-南段断裂与金矿成矿关系研究（2025）",
        "source_url": "https://xbdz.net.cn/cn/article/pdf/preview/10.12401/j.nwg.2025002.pdf",
        "source_policy": (
            "public_research; regional ore-control reference; "
            "not a site-specific reserve estimate"
        ),
    },
)


def _ensure_knowledge_base(engine) -> None:
    now = datetime.now(UTC)
    with Session(engine) as session:
        row = session.get(KnowledgeBase, KNOWLEDGE_BASE_ID)
        if row is None:
            row = KnowledgeBase(
                id=KNOWLEDGE_BASE_ID,
                name="招远金矿找矿公开资料知识库",
                description="招远金矿找矿演示使用的公开矿产资料；结论必须保留原始引用。",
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
            session.add(row)
        else:
            row.name = "招远金矿找矿公开资料知识库"
            row.description = "招远金矿找矿演示使用的公开矿产资料；结论必须保留原始引用。"
            row.project_id = PROJECT_ID
            row.status = "ready" if row.status in {"ready", "published"} else "draft"
            row.updated_at = now
        session.commit()


def _annotate_sources(engine) -> None:
    specs = {item["file_id"]: item for item in SOURCE_SPECS}
    with Session(engine) as session:
        rows = list(
            session.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.knowledge_base_id == KNOWLEDGE_BASE_ID
                )
            )
        )
        for row in rows:
            spec = specs.get(row.file_id)
            if spec is None:
                continue
            row.metadata_json = {
                **(row.metadata_json or {}),
                "source_url": spec["source_url"],
                "source_file": str(spec["source_file"].relative_to(PROJECT_ROOT)),
                "project_id": PROJECT_ID,
                "source_policy": spec["source_policy"],
            }
        session.commit()


async def _ingest(engine) -> dict[str, object]:
    pipeline = KnowledgeIngestionPipeline(
        engine,
        LocalFileStorage(MANAGED_KNOWLEDGE_ROOT),
    )
    results = []
    for spec in SOURCE_SPECS:
        source_file = spec["source_file"]
        if not source_file.is_file():
            raise FileNotFoundError(f"real source PDF not found: {source_file}")
        results.append(
            await pipeline.ingest(
                knowledge_base_id=KNOWLEDGE_BASE_ID,
                project_id=PROJECT_ID,
                file_id=spec["file_id"],
                file_name=source_file.name,
                mime_type="application/pdf",
                content=source_file.read_bytes(),
                title=spec["title"],
                duplicate_policy="skip",
            )
        )
    _annotate_sources(engine)
    with Session(engine) as session:
        documents = list(
            session.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.knowledge_base_id == KNOWLEDGE_BASE_ID
                )
            )
        )
    return {
        "knowledge_base_id": KNOWLEDGE_BASE_ID,
        "project_id": PROJECT_ID,
        "source_urls": [item["source_url"] for item in SOURCE_SPECS],
        "results": [result.model_dump(mode="json") for result in results],
        "documents": [
            {
                "id": row.id,
                "title": row.title,
                "file_id": row.file_id,
                "status": row.status,
                "page_count": row.page_count,
                "chunk_count": (row.metadata_json or {}).get("chunk_count", 0),
                "source_url": (row.metadata_json or {}).get("source_url"),
            }
            for row in documents
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=settings.stage4_database_url)
    args = parser.parse_args()
    engine = create_engine(args.database_url, pool_pre_ping=True)
    _ensure_knowledge_base(engine)
    result = asyncio.run(_ingest(engine))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
