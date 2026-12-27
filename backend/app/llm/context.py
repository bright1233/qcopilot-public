from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_current_context: ContextVar[dict[str, Any] | None] = ContextVar(
    "qcopilot_llm_context", default=None
)


@contextmanager
def llm_call_context(**values: Any):
    token = _current_context.set(values)
    try:
        yield
    finally:
        _current_context.reset(token)


def get_llm_call_context() -> dict[str, Any]:
    return dict(_current_context.get() or {})
