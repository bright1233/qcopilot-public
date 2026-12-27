import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from app.llm.exceptions import (
    LLMAuthenticationError,
    LLMConnectionError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
)

T = TypeVar("T")
RETRYABLE_ERRORS = (LLMTimeoutError, LLMRateLimitError, LLMConnectionError, LLMUnavailableError)


async def with_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    max_retries: int,
    backoff_base: float = 0.05,
    on_retry: Callable[[int, Exception], None] | None = None,
) -> T:
    attempt = 0
    while True:
        try:
            return await operation()
        except LLMAuthenticationError:
            raise
        except RETRYABLE_ERRORS as error:
            if attempt >= max_retries:
                raise
            if on_retry is not None:
                on_retry(attempt + 1, error)
            await asyncio.sleep(backoff_base * (2**attempt))
            attempt += 1
