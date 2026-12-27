from __future__ import annotations

import asyncio
import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings


class EmbeddingProvider(Protocol):
    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class EmbeddingUnavailableError(RuntimeError):
    pass


class EmbeddingSpaceMismatchError(ValueError):
    pass


class EmbeddingConfig(BaseModel):
    provider: str = "mock"
    model: str = "mock-geology-v1"
    dimension: int = Field(default=128, ge=1)
    version: str = "v1"
    storage_column: str = "embedding"
    batch_size: int = Field(default=10, ge=1, le=10)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)
    base_url: str = ""
    api_key: str = ""
    timeout_seconds: float = Field(default=30, gt=0)

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> EmbeddingConfig:
        config = settings or get_settings()
        provider = config.embedding_provider.lower()
        model = config.embedding_model
        if provider == "qwen":
            model = config.qwen_embedding_model
        return cls(
            provider=provider,
            model=model,
            dimension=config.embedding_dimension,
            version=config.embedding_version,
            storage_column=config.embedding_storage_column,
            batch_size=min(config.embedding_batch_size, 10),
            max_retries=config.embedding_max_retries,
            retry_delay_seconds=config.embedding_retry_delay_seconds,
            base_url=config.qwen_embedding_base_url,
            api_key=config.qwen_api_key or config.dashscope_api_key,
            timeout_seconds=config.embedding_timeout_seconds,
        )


@dataclass(frozen=True)
class EmbeddingSpace:
    provider: str
    model: str
    dimension: int
    version: str
    storage_column: str


class MockEmbeddingProvider:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        values: list[float] = []
        counter = 0
        while len(values) < self.dimension:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            values.extend((byte / 127.5) - 1 for byte in digest)
            counter += 1
        vector = values[: self.dimension]
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class QwenEmbeddingProvider:
    def __init__(self, config: EmbeddingConfig, client: Any | None = None) -> None:
        self.config = config
        self.client = client

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.config.batch_size):
            vectors.extend(
                await self._request(list(texts[start : start + self.config.batch_size]))
            )
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._request([text])
        return vectors[0]

    async def _request(self, inputs: list[str]) -> list[list[float]]:
        if not self.config.api_key:
            raise EmbeddingUnavailableError("Qwen embedding API key is not configured")
        if not self.config.base_url:
            raise EmbeddingUnavailableError("Qwen embedding base URL is not configured")
        payload = {
            "model": self.config.model,
            "input": inputs,
            "dimensions": self.config.dimension,
            "encoding_format": "float",
        }
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        client = self.client or httpx.AsyncClient(timeout=self.config.timeout_seconds)
        close_client = self.client is None
        try:
            for attempt in range(self.config.max_retries + 1):
                try:
                    response = await client.post(
                        f"{self.config.base_url.rstrip('/')}/embeddings",
                        json=payload,
                        headers=headers,
                    )
                    response.raise_for_status()
                    data = response.json().get("data", [])
                    if len(data) != len(inputs):
                        raise EmbeddingUnavailableError(
                            "Qwen embedding response count does not match request count"
                        )
                    ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
                    if [int(item.get("index", -1)) for item in ordered] != list(
                        range(len(inputs))
                    ):
                        raise EmbeddingUnavailableError(
                            "Qwen embedding response indexes are invalid"
                        )
                    return [list(map(float, item["embedding"])) for item in ordered]
                except EmbeddingUnavailableError:
                    raise
                except httpx.HTTPStatusError as exc:
                    if (
                        attempt >= self.config.max_retries
                        or exc.response.status_code not in {408, 409, 429}
                        and exc.response.status_code < 500
                    ):
                        raise EmbeddingUnavailableError("Qwen embedding request failed") from exc
                except httpx.TransportError as exc:
                    if attempt >= self.config.max_retries:
                        raise EmbeddingUnavailableError("Qwen embedding request failed") from exc
                except (KeyError, TypeError, ValueError, IndexError) as exc:
                    raise EmbeddingUnavailableError("Qwen embedding request failed") from exc
                except Exception as exc:  # noqa: BLE001 - HTTP stack stream failures are degradable
                    if attempt >= self.config.max_retries:
                        raise EmbeddingUnavailableError("Qwen embedding request failed") from exc
                await asyncio.sleep(self.config.retry_delay_seconds * (attempt + 1))
            raise EmbeddingUnavailableError("Qwen embedding request failed")
        finally:
            if close_client:
                await client.aclose()

class EmbeddingGateway:
    def __init__(
        self,
        config: EmbeddingConfig,
        provider: EmbeddingProvider | None = None,
    ) -> None:
        self.config = config
        self.space = EmbeddingSpace(
            provider=config.provider,
            model=config.model,
            dimension=config.dimension,
            version=config.version,
            storage_column=config.storage_column,
        )
        if provider is not None:
            self.provider = provider
        elif config.provider == "mock":
            self.provider = MockEmbeddingProvider(config.dimension)
        elif config.provider == "qwen":
            self.provider = QwenEmbeddingProvider(config)
        else:
            raise ValueError(f"unsupported embedding provider: {config.provider}")

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = await self.provider.embed_documents(texts)
        self._validate(vectors)
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vector = await self.provider.embed_query(text)
        self._validate([vector])
        return vector

    def _validate(self, vectors: list[list[float]]) -> None:
        for vector in vectors:
            if len(vector) != self.config.dimension:
                raise EmbeddingSpaceMismatchError(
                    f"embedding dimension {len(vector)} does not match configured "
                    f"space {self.config.dimension}"
                )
