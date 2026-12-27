"""Run the Stage 7.5 real Stage 5 RAG evidence probe."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from run_windows import load_env_file  # noqa: E402

PROJECT_ID = "project_001"
KNOWLEDGE_BASE_ID = "kb_stage75_project_a"
QUERIES = [
    # The published v2 fixture contains hazard records; the older v1-only
    # NE35° example must not be treated as current evidence.
    "隐蔽致灾因素",
    "卸荷裂隙",
    "边坡稳定性",
    "软弱夹层",
    "排水维护",
    "高陡边坡",
]


async def run() -> dict:
    # Application modules are imported only after the selected dotenv file is
    # loaded.  Importing them first makes Settings read the caller's current
    # directory and can silently select the development Mock providers.
    from app.core.config import settings  # noqa: PLC0415
    from app.reporting.resolvers import RAGEvidenceResolver  # noqa: PLC0415

    resolver = RAGEvidenceResolver()
    rows: list[dict] = []
    for index, query in enumerate(QUERIES, start=1):
        result = await resolver.resolve(
            query,
            project_id=PROJECT_ID,
            user_id="stage75-user-a",
            task_id=f"stage75-rag-{index}",
            permissions=[f"knowledge_base:{KNOWLEDGE_BASE_ID}"],
            knowledge_base_ids=[KNOWLEDGE_BASE_ID],
        )
        rows.append(
            {
                "query": query,
                "status": result.status,
                "evidence_count": len(result.evidences),
                "citation_count": len(result.citations),
                "citations": [
                    {
                        key: citation.get(key)
                        for key in (
                            "citation_id",
                            "document_id",
                            "document_title",
                            "page_start",
                            "page_end",
                            "chunk_id",
                        )
                    }
                    for citation in result.citations
                ],
                "source_refs": [item.model_dump(mode="json") for item in result.source_refs],
                "warnings": result.warnings,
                "message": result.message,
            }
        )

    missing_query = "STAGE75-NO-EVIDENCE-9F2A"
    missing = await resolver.resolve(
        missing_query,
        project_id=PROJECT_ID,
        user_id="stage75-user-a",
        task_id="stage75-rag-missing",
        permissions=[f"knowledge_base:{KNOWLEDGE_BASE_ID}"],
        knowledge_base_ids=[KNOWLEDGE_BASE_ID],
    )
    payload = {
        "project_id": PROJECT_ID,
        "knowledge_base_id": KNOWLEDGE_BASE_ID,
        "embedding_provider": settings.embedding_provider,
        "rerank_provider": settings.rerank_provider,
        "evidence_queries": rows,
        "missing_evidence": {
            "query": missing_query,
            "status": missing.status,
            "evidence_count": len(missing.evidences),
            "citation_count": len(missing.citations),
            "warnings": missing.warnings,
            "message": missing.message,
        },
    }
    evidence_path = Path(__file__).resolve().parents[2] / "runtime" / "stage75" / "evidence"
    evidence_path.mkdir(parents=True, exist_ok=True)
    (evidence_path / "stage9-rag.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=str(BACKEND_ROOT / ".env.production"),
        help="dotenv file loaded before importing the application settings",
    )
    args = parser.parse_args()
    load_env_file(args.env_file)
    print(json.dumps(asyncio.run(run()), ensure_ascii=True, indent=2))
