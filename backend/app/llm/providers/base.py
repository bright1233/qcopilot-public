from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.llm.models import LLMRequest, LLMResponse, LLMStreamChunk


class BaseLLMProvider(ABC):
    name: str

    def __init__(self, *, api_key: str = "", base_url: str = "") -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    @abstractmethod
    async def chat(self, request: LLMRequest) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        raise NotImplementedError
