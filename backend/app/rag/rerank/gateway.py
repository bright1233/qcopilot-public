from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings


class RerankCandidate(BaseModel):
    chunk_id: str
    text: str
    heading_path: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    base_score: float = 0.0


class RerankResult(BaseModel):
    chunk_id: str
    rerank_score: float
    rank: int = Field(ge=1)
    fallback: bool = False


class RerankConfig(BaseModel):
    provider: str = "mock"
    model: str = "mock-geology-rerank-v1"
    candidate_limit: int = Field(default=30, ge=1, le=200)
    top_n: int = Field(default=8, ge=1, le=200)
    max_text_chars: int = Field(default=4000, ge=100)
    timeout_seconds: float = Field(default=30, gt=0)
    api_key: str = ""
    base_url: str = ""
    instruct: str = ""
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> RerankConfig:
        config = settings or get_settings()
        provider = config.rerank_provider.lower()
        model = config.rerank_model if provider == "mock" else config.qwen_rerank_model
        return cls(
            provider=provider,
            model=model,
            timeout_seconds=config.rerank_timeout_seconds,
            api_key=config.qwen_api_key or config.dashscope_api_key,
            base_url=config.qwen_rerank_base_url or _workspace_rerank_base_url(config),
            top_n=config.rerank_top_n,
            instruct=config.rerank_instruct,
            max_retries=config.rerank_max_retries,
            retry_delay_seconds=config.rerank_retry_delay_seconds,
        )


class RerankUnavailableError(RuntimeError):
    pass


class RerankProvider(Protocol):
    async def rerank(
        self, query: str, candidates: Sequence[RerankCandidate]
    ) -> list[float]: ...


class LocalKeywordRerankProvider:
    """Deterministic local reranker for offline production validation."""

    async def rerank(self, query: str, candidates: Sequence[RerankCandidate]) -> list[float]:
        query_terms = set(_terms(query))
        scores: list[float] = []
        for candidate in candidates:
            content = " ".join([*candidate.heading_path, candidate.text])
            candidate_terms = set(_terms(content))
            overlap = len(query_terms.intersection(candidate_terms))
            exact = 1.0 if query and query.lower() in content.lower() else 0.0
            scores.append(
                exact * 2 + overlap / max(len(query_terms), 1) + candidate.base_score * 0.01
            )
        return scores


# Backward-compatible name for the Stage 5 development configuration.
MockRerankProvider = LocalKeywordRerankProvider


class QwenRerankProvider:
    def __init__(self, config: RerankConfig, client: Any | None = None) -> None:
        self.config = config
        self.client = client

    async def rerank(self, query: str, candidates: Sequence[RerankCandidate]) -> list[float]:
        if not self.config.api_key:
            raise RerankUnavailableError("Qwen rerank API key is not configured")
        if not self.config.base_url:
            raise RerankUnavailableError(
                "Qwen rerank base URL or workspace endpoint is not configured"
            )
        documents = [
            " > ".join(candidate.heading_path) + "\n" + candidate.text[: self.config.max_text_chars]
            for candidate in candidates
        ]
        client = self.client or httpx.AsyncClient(timeout=self.config.timeout_seconds)
        close_client = self.client is None
        try:
            payload = {
                "model": self.config.model,
                "query": query,
                "documents": documents,
                "top_n": min(self.config.top_n, len(documents)),
                **({"instruct": self.config.instruct} if self.config.instruct else {}),
            }
            for attempt in range(self.config.max_retries + 1):
                try:
                    response = await client.post(
                        _rerank_endpoint(self.config.base_url),
                        headers={"Authorization": f"Bearer {self.config.api_key}"},
                        json=payload,
                    )
                    response.raise_for_status()
                    items = sorted(
                        response.json().get("results", []),
                        key=lambda item: item.get("index", 0),
                    )
                    if candidates and not items:
                        raise RerankUnavailableError(
                            "Qwen rerank response did not contain results"
                        )
                    scores = [0.0] * len(candidates)
                    for item in items:
                        index = int(item["index"])
                        if index < 0 or index >= len(candidates):
                            raise RerankUnavailableError(
                                "Qwen rerank response index is invalid"
                            )
                        scores[index] = float(
                            item.get("relevance_score", item.get("score", 0))
                        )
                    return scores
                except RerankUnavailableError:
                    raise
                except httpx.HTTPStatusError as exc:
                    retryable = exc.response.status_code in {408, 409, 429} or (
                        exc.response.status_code >= 500
                    )
                    if not retryable or attempt >= self.config.max_retries:
                        raise RerankUnavailableError("Qwen rerank request failed") from exc
                except httpx.TransportError as exc:
                    if attempt >= self.config.max_retries:
                        raise RerankUnavailableError("Qwen rerank request failed") from exc
                except (KeyError, TypeError, ValueError, IndexError) as exc:
                    raise RerankUnavailableError("Qwen rerank request failed") from exc
                except Exception as exc:  # noqa: BLE001 - HTTP stack stream failures are degradable
                    if attempt >= self.config.max_retries:
                        raise RerankUnavailableError("Qwen rerank request failed") from exc
                await asyncio.sleep(self.config.retry_delay_seconds * (attempt + 1))
            raise RerankUnavailableError("Qwen rerank request failed")
        finally:
            if close_client:
                await client.aclose()


class RerankGateway:
    def __init__(self, config: RerankConfig, provider: RerankProvider | None = None) -> None:
        self.config = config
        if provider is not None:
            self.provider = provider
        elif config.provider in {"mock", "local"}:
            self.provider = LocalKeywordRerankProvider()
        elif config.provider == "qwen":
            self.provider = QwenRerankProvider(config)
        else:
            raise ValueError(f"unsupported rerank provider: {config.provider}")

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
        *,
        fallback: Sequence[RerankResult] | None = None,
    ) -> tuple[list[RerankResult], list[str]]:
        bounded = list(candidates[: self.config.candidate_limit])
        if not bounded:
            return [], []
        try:
            scores = await self.provider.rerank(query, bounded)
            if len(scores) != len(bounded):
                raise RerankUnavailableError("reranker returned an unexpected candidate count")
            order = sorted(
                range(len(bounded)), key=lambda index: (-scores[index], bounded[index].chunk_id)
            )
            return [
                RerankResult(
                    chunk_id=bounded[index].chunk_id,
                    rerank_score=scores[index],
                    rank=rank,
                )
                for rank, index in enumerate(order[: self.config.top_n], start=1)
            ], []
        except RerankUnavailableError:
            if fallback is not None:
                return [
                    item.model_copy(update={"fallback": True})
                    for item in fallback[: self.config.top_n]
                ], ["rerank_unavailable", "rerank_degraded"]
            return [
                RerankResult(
                    chunk_id=candidate.chunk_id,
                    rerank_score=candidate.base_score,
                    rank=rank,
                    fallback=True,
                )
                for rank, candidate in enumerate(bounded[: self.config.top_n], start=1)
            ], ["rerank_unavailable", "rerank_degraded"]


def _terms(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*|[\u4e00-\u9fff]", text.lower())


def _workspace_rerank_base_url(settings: Settings | None = None) -> str:
    config = settings or get_settings()
    if not config.qwen_workspace_id or not config.qwen_region:
        return ""
    return (
        f"https://{config.qwen_workspace_id}.{config.qwen_region}"
        ".maas.aliyuncs.com/compatible-api/v1"
    )


def _rerank_endpoint(base_url: str) -> str:
    """Normalize a compatible API base URL or an explicit endpoint."""

    normalized = base_url.rstrip("/")
    if normalized.endswith("/reranks"):
        return normalized
    if normalized.endswith("/rerank"):
        return normalized[:-6] + "reranks"
    return normalized + "/reranks"
