from __future__ import annotations

from copy import deepcopy
from typing import Any


class LocalStateConflict(ValueError):
    """Raised when a subgraph commits against an old local-state version."""


class LocalStateManager:
    """Bounded namespace manager for domain-local Graph state."""

    MAX_KEYS = 32
    MAX_VALUE_CHARS = 4000

    @classmethod
    def read(cls, state: dict[str, Any], namespace: str) -> dict[str, Any]:
        raw = state.get("agent_local", {}).get(namespace, {})
        return deepcopy(raw) if isinstance(raw, dict) else {}

    @classmethod
    def commit(
        cls,
        state: dict[str, Any],
        namespace: str,
        patch: dict[str, Any],
        *,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        local = dict(state.get("agent_local", {}))
        current = cls.read(state, namespace)
        current_version = int(current.get("version", 0) or 0)
        if expected_version is not None and current_version != expected_version:
            raise LocalStateConflict(
                f"local state version conflict: {namespace} expected={expected_version} "
                f"actual={current_version}"
            )
        if len(patch) > cls.MAX_KEYS:
            raise ValueError("local state patch contains too many keys")
        merged = {**current, **patch, "version": current_version + 1}
        for key, value in merged.items():
            if len(str(value)) > cls.MAX_VALUE_CHARS:
                raise ValueError(f"local state value is too large: {namespace}.{key}")
        local[namespace] = merged
        state["agent_local"] = local
        return deepcopy(merged)

    @staticmethod
    def compact_result(result: dict[str, Any]) -> dict[str, Any]:
        error = result.get("error")
        return {
            "status": "completed" if result.get("success") else "failed",
            "result_type": result.get("result_type"),
            "error_code": error.get("code") if isinstance(error, dict) else None,
        }
