"""Run a non-secret live smoke test for the configured Qwen RAG providers."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from run_windows import load_env_file  # noqa: E402


async def _run() -> int:
    from app.rag.embedding.gateway import EmbeddingConfig, EmbeddingGateway  # noqa: PLC0415
    from app.rag.rerank.gateway import (  # noqa: PLC0415
        RerankCandidate,
        RerankConfig,
        RerankGateway,
    )

    embedding_config = EmbeddingConfig.from_settings()
    embedding_ok = False
    try:
        vector = await EmbeddingGateway(embedding_config).embed_query(
            "金矿蚀变带与断裂构造的关系"
        )
        embedding_ok = len(vector) == embedding_config.dimension
        print(f"embedding: {'PASS' if embedding_ok else 'FAIL'} dimension={len(vector)}")
    except Exception as exc:  # noqa: BLE001 - smoke output intentionally hides secrets
        print(f"embedding: FAIL error={type(exc).__name__}")

    rerank_config = RerankConfig.from_settings()
    rerank_ok = False
    try:
        results, warnings = await RerankGateway(rerank_config).rerank(
            "金矿蚀变带",
            [
                RerankCandidate(chunk_id="smoke-1", text="区域地质背景与断裂构造"),
                RerankCandidate(chunk_id="smoke-2", text="与问题无关的段落"),
            ],
        )
        rerank_ok = bool(results) and not warnings
        print(
            f"rerank: {'PASS' if rerank_ok else 'FAIL'} results={len(results)} "
            f"warnings={','.join(warnings) or 'none'} "
            f"endpoint_configured={bool(rerank_config.base_url)}"
        )
    except Exception as exc:  # noqa: BLE001 - smoke output intentionally hides secrets
        print(
            f"rerank: FAIL error={type(exc).__name__} "
            f"endpoint_configured={bool(rerank_config.base_url)}"
        )

    return 0 if embedding_ok and rerank_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--env-file",
        default=str(BACKEND / ".env.production"),
        help="dotenv file loaded before application settings",
    )
    args = parser.parse_args()
    load_env_file(args.env_file)
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
