import json

import httpx
import pytest

from app.rag.rerank.gateway import (
    QwenRerankProvider,
    RerankCandidate,
    RerankConfig,
    RerankGateway,
    RerankResult,
    RerankUnavailableError,
)


@pytest.mark.asyncio
async def test_mock_reranker_prioritizes_exact_identifier() -> None:
    gateway = RerankGateway(RerankConfig(provider="mock", candidate_limit=5))
    results, warnings = await gateway.rerank(
        "ZK101",
        [
            RerankCandidate(chunk_id="a", text="区域地质背景"),
            RerankCandidate(chunk_id="b", text="ZK101 揭露黄铁矿化", base_score=0.5),
        ],
    )
    assert not warnings
    assert results[0].chunk_id == "b"
    assert not results[0].fallback


@pytest.mark.asyncio
async def test_rerank_falls_back_to_rrf_when_provider_unavailable() -> None:
    class BrokenProvider:
        async def rerank(self, query, candidates):
            raise RerankUnavailableError("offline")

    gateway = RerankGateway(
        RerankConfig(provider="qwen"),
        provider=BrokenProvider(),
    )
    fallback = [RerankResult(chunk_id="c1", rerank_score=0.1, rank=1)]
    results, warnings = await gateway.rerank(
        "query",
        [RerankCandidate(chunk_id="c1", text="evidence")],
        fallback=fallback,
    )
    assert results[0].fallback
    assert warnings == ["rerank_unavailable", "rerank_degraded"]


@pytest.mark.asyncio
async def test_qwen_rerank_uses_workspace_reranks_endpoint_and_top_n() -> None:
    requests: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/reranks")
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.2},
                ]
            },
        )

    config = RerankConfig(
        provider="qwen",
        model="qwen3-rerank",
        candidate_limit=3,
        top_n=2,
        instruct="answer with factual evidence",
        base_url="https://workspace.cn-hangzhou.maas.aliyuncs.com/compatible-api/v1",
        api_key="test-key",
    )
    candidates = [
        RerankCandidate(chunk_id="c1", text="first"),
        RerankCandidate(chunk_id="c2", text="second"),
        RerankCandidate(chunk_id="c3", text="third"),
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenRerankProvider(config, client=client)
        results, warnings = await RerankGateway(config, provider=provider).rerank(
            "query", candidates
        )

    assert not warnings
    assert [item.chunk_id for item in results] == ["c2", "c1"]
    assert len(requests) == 1
    assert requests[0]["top_n"] == 2
    assert requests[0]["instruct"] == "answer with factual evidence"


@pytest.mark.asyncio
async def test_qwen_rerank_converts_http_stream_failure_to_safe_fallback() -> None:
    class BrokenClient:
        async def post(self, *args, **kwargs):
            del args, kwargs
            raise RuntimeError("EndOfStream")

    config = RerankConfig(
        provider="qwen",
        base_url="https://embedding.example/v1",
        api_key="test-key",
        max_retries=0,
    )
    provider = QwenRerankProvider(config, client=BrokenClient())
    fallback = [RerankResult(chunk_id="c1", rerank_score=0.1, rank=1)]

    results, warnings = await RerankGateway(config, provider=provider).rerank(
        "query",
        [RerankCandidate(chunk_id="c1", text="evidence")],
        fallback=fallback,
    )

    assert results[0].fallback is True
    assert warnings == ["rerank_unavailable", "rerank_degraded"]
