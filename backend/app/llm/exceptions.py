class LLMError(Exception):
    """Base class for errors that can be handled by the gateway."""


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    pass


class LLMAuthenticationError(LLMError):
    pass


# Backward-compatible alias used by the Stage 3 tests and callers.
LLMAuthError = LLMAuthenticationError


class LLMConnectionError(LLMError):
    pass


class LLMInvalidResponseError(LLMError):
    pass


class LLMToolCallError(LLMError):
    pass


class LLMProviderError(LLMError):
    pass


class LLMStructuredOutputError(LLMError):
    pass


class LLMUnavailableError(LLMError):
    """Temporary provider unavailability; eligible for finite retry."""

    pass
