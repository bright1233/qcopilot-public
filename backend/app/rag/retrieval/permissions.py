from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field


class PermissionContext(BaseModel):
    user_id: str
    project_id: str | None = None
    allowed_knowledge_bases: list[str] = Field(default_factory=list)
    allowed_documents: list[str] = Field(default_factory=list)

    def filter_knowledge_bases(self, requested: Sequence[str] | None) -> list[str]:
        allowed = set(self.allowed_knowledge_bases)
        if requested is None:
            return sorted(allowed)
        return sorted(allowed.intersection(requested))

    def filter_documents(self, requested: Sequence[str] | None) -> list[str] | None:
        if not self.allowed_documents:
            return list(requested) if requested is not None else None
        allowed = set(self.allowed_documents)
        if requested is None:
            return sorted(allowed)
        return sorted(allowed.intersection(requested))
