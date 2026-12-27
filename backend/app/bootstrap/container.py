"""Composition root for long-lived application dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.platform.readiness.service import PlatformReadinessService


@dataclass(frozen=True)
class AppContainer:
    """Dependencies shared by HTTP handlers and the application lifespan."""

    settings: Any
    copilot_orchestrator: Any
    workflow_service: Any
    rate_limiter: Any
    platform_readiness: PlatformReadinessService


def build_container(
    *,
    settings: Any,
    copilot_orchestrator: Any,
    workflow_service: Any,
    rate_limiter: Any,
) -> AppContainer:
    """Build the platform-facing dependency graph without opening resources."""

    readiness = PlatformReadinessService(
        workflow_diagnostics=workflow_service.diagnostics,
        copilot_diagnostics=copilot_orchestrator.checkpoint_factory.diagnostics,
        runtime_diagnostics=settings.runtime_diagnostics,
        rate_limiter=rate_limiter,
        rate_limit_enabled=settings.rate_limit_enabled,
        production_runtime=settings.is_production_runtime,
    )
    return AppContainer(
        settings=settings,
        copilot_orchestrator=copilot_orchestrator,
        workflow_service=workflow_service,
        rate_limiter=rate_limiter,
        platform_readiness=readiness,
    )


__all__ = ["AppContainer", "build_container"]

