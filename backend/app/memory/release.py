"""Deterministic memory rollout gates and local release checks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.core.config import Settings


@dataclass(frozen=True)
class MemoryReleaseGate:
    settings: Settings

    def project_in_rollout(self, project_id: str) -> bool:
        if not self.settings.memory_rollout_project_ids:
            bucket = int(hashlib.sha256(project_id.encode("utf-8")).hexdigest()[:8], 16) % 100
            return bucket < self.settings.memory_rollout_percent
        return project_id in set(self.settings.memory_rollout_project_ids)

    def read_enabled(self, project_id: str) -> bool:
        return (
            self.settings.memory_read_enabled
            and self.settings.memory_rollout_stage in {"readonly", "candidate", "hybrid", "all"}
            and self.project_in_rollout(project_id)
        )

    def candidate_enabled(self, project_id: str) -> bool:
        return (
            self.settings.memory_candidate_enabled
            and self.settings.memory_rollout_stage in {"candidate", "hybrid", "all"}
            and self.project_in_rollout(project_id)
        )

    def vector_enabled(self, project_id: str) -> bool:
        return (
            self.settings.memory_vector_enabled
            and self.settings.memory_rollout_stage in {"hybrid", "all"}
            and self.project_in_rollout(project_id)
        )

    def rollback(self) -> dict[str, object]:
        """Apply and return the safe runtime settings for an emergency rollback."""

        return self.apply_rollback()

    def apply_rollback(self) -> dict[str, object]:
        """Disable all memory injection paths in the current process."""

        self.settings.memory_read_enabled = False
        self.settings.memory_candidate_enabled = False
        self.settings.memory_vector_enabled = False
        self.settings.memory_rollout_stage = "off"

        return {
            "memory_read_enabled": False,
            "memory_candidate_enabled": False,
            "memory_vector_enabled": False,
            "stage": "off",
            "reason": "rollback_to_no_memory_injection",
        }


__all__ = ["MemoryReleaseGate"]
