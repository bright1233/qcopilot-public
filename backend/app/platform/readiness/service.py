"""Application-level readiness aggregation.

Domain runtimes still own their detailed probes, while this service owns the
public platform readiness contract and keeps HTTP handlers thin.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class PlatformReadinessService:
    def __init__(
        self,
        *,
        workflow_diagnostics: Callable[[], dict[str, Any]],
        copilot_diagnostics: Callable[[], dict[str, Any]],
        runtime_diagnostics: Callable[[], dict[str, Any]],
        rate_limiter: Any,
        rate_limit_enabled: bool,
        production_runtime: bool,
    ) -> None:
        self._workflow_diagnostics = workflow_diagnostics
        self._copilot_diagnostics = copilot_diagnostics
        self._runtime_diagnostics = runtime_diagnostics
        self._rate_limiter = rate_limiter
        self._rate_limit_enabled = rate_limit_enabled
        self._production_runtime = production_runtime

    def snapshot(self) -> dict[str, Any]:
        diagnostics = self._workflow_diagnostics()
        copilot = self._copilot_diagnostics()
        runtime_config = self._runtime_diagnostics()
        shared_rate_limiter_ready = (
            not self._rate_limit_enabled
            or not self._production_runtime
            or bool(getattr(self._rate_limiter, "is_shared", False))
        )
        required = (
            diagnostics.get("platform", {}).get("status") == "ready"
            and copilot.get("status") == "ready"
            and runtime_config.get("status") == "ready"
            and shared_rate_limiter_ready
        )
        return {
            "status": "ready" if required else "not_ready",
            "runtime_config": runtime_config,
            "shared_rate_limiter_ready": shared_rate_limiter_ready,
            "copilot": copilot,
            **diagnostics,
        }

    def capabilities(self) -> dict[str, Any]:
        diagnostics = self._workflow_diagnostics()
        return {
            "contract_version": diagnostics.get("readiness_contract_version", "stage9.5.v1"),
            "checked_at": diagnostics.get("capability_snapshot_checked_at"),
            "capabilities": diagnostics.get("capabilities", []),
            "workers": diagnostics.get("workers", []),
        }


__all__ = ["PlatformReadinessService"]

