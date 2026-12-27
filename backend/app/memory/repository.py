"""Repository boundary used by memory loaders and workers.

The concrete implementation remains ``MemoryRepository`` for compatibility.
Keeping a small protocol here prevents Agent code from depending on the global
singleton and makes a transaction-scoped test repository easy to inject.
"""

from __future__ import annotations

from collections.abc import Protocol
from typing import Any

from app.memory.service import MemoryRepository


class MemoryRepositoryProtocol(Protocol):
    def snapshot(self, *, project_id: str, session_id: str, user_id: str) -> dict[str, Any]: ...

    def recall(
        self,
        *,
        project_id: str,
        user_id: str,
        conversation_id: str | None = None,
        query: str,
        memory_type: str | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> tuple[list[dict[str, Any]], int]: ...

    def get(
        self,
        memory_id: str,
        *,
        project_id: str | None = None,
        user_id: str | None = None,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None: ...


SQLAlchemyMemoryRepository = MemoryRepository

__all__ = ["MemoryRepositoryProtocol", "SQLAlchemyMemoryRepository"]
