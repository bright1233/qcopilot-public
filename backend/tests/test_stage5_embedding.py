import json

import httpx
import pytest

from app.rag.embedding.gateway import (
    EmbeddingConfig,
    EmbeddingGateway,
    EmbeddingSpaceMismatchError,
    EmbeddingUnavailableError,
    QwenEmbeddingProvider,
)


@pytest.mark.asyncio
async def test_mock_embedding_is_deterministic_and_versioned() -> None:
    gateway = EmbeddingGateway(
        EmbeddingConfig(provider="mock", model="mock-v1", dimension=16, version="v1")
    )
    first = await gateway.embed_query("Au 异常")
    second = await gateway.embed_query("Au 异常")
    assert first == second
    assert len(first) == 16
    assert gateway.space.version == "v1"
    assert gateway.space.dimension == 16


@pytest.mark.asyncio
async def test_embedding_gateway_rejects_dimension_mismatch_without_fallback() -> None:
    class WrongProvider:
        async def embed_documents(self, texts):
            return [[0.1, 0.2] for _ in texts]

        async def embed_query(self, text):
            return [0.1, 0.2]

    gateway = EmbeddingGateway(
        EmbeddingConfig(provider="qwen", model="qwen-test", dimension=3, version="v1"),
        provider=WrongProvider(),
    )
    with pytest.raises(EmbeddingSpaceMismatchError):
        await gateway.embed_query("query")


@pytest.mark.asyncio
async def test_qwen_embedding_uses_native_dimensions_and_batches_in_order() -> None:
    requests: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [float(index), 1.0, 0.0]}
                    for index in reversed(range(len(body["input"])))
                ]
            },
        )

    config = EmbeddingConfig(
        provider="qwen",
        model="text-embedding-v4",
        dimension=3,
        version="v2",
        storage_column="embedding_v2",
        batch_size=2,
        base_url="https://embedding.example/v1",
        api_key="test-key",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenEmbeddingProvider(config, client=client)
        vectors = await EmbeddingGateway(config, provider=provider).embed_documents(
            ["a", "b", "c", "d", "e"]
        )

    assert len(vectors) == 5
    assert [len(item["input"]) for item in requests] == [2, 2, 1]
    assert all(item["dimensions"] == 3 for item in requests)
    assert all(item["encoding_format"] == "float" for item in requests)
    assert vectors[0] == [0.0, 1.0, 0.0]


@pytest.mark.asyncio
async def test_qwen_embedding_does_not_project_wrong_provider_dimension() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2, 3, 4]}]})

    config = EmbeddingConfig(
        provider="qwen",
        model="text-embedding-v4",
        dimension=3,
        base_url="https://embedding.example/v1",
        api_key="test-key",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenEmbeddingProvider(config, client=client)
        with pytest.raises(EmbeddingSpaceMismatchError):
            await EmbeddingGateway(config, provider=provider).embed_query("query")


@pytest.mark.asyncio
async def test_qwen_embedding_converts_http_stream_failure_to_unavailable() -> None:
    class BrokenClient:
        async def post(self, *args, **kwargs):
            del args, kwargs
            raise RuntimeError("EndOfStream")

    config = EmbeddingConfig(
        provider="qwen",
        model="text-embedding-v4",
        dimension=3,
        base_url="https://embedding.example/v1",
        api_key="test-key",
        max_retries=0,
    )
    provider = QwenEmbeddingProvider(config, client=BrokenClient())

    with pytest.raises(EmbeddingUnavailableError):
        await provider.embed_query("query")
