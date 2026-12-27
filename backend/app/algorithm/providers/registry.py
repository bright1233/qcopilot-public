from __future__ import annotations

import builtins
from typing import Any

from .base import AlgorithmProvider, StaticProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, AlgorithmProvider] = {}

    def register(self, provider: AlgorithmProvider) -> None:
        if provider.name in self._providers:
            raise ValueError(f"provider already registered: {provider.name}")
        self._providers[provider.name] = provider

    def get(self, name: str) -> AlgorithmProvider:
        return self._providers[name]

    def list(self) -> builtins.list[AlgorithmProvider]:
        return [self._providers[key] for key in sorted(self._providers)]

    def capabilities(self) -> builtins.list[dict[str, Any]]:
        return [provider.capability().__dict__ for provider in self.list()]


provider_registry = ProviderRegistry()
provider_registry.register(StaticProvider("python"))
for _name in ("gdal", "grass", "saga"):
    provider_registry.register(
        StaticProvider(_name, available=False, reason="provider_worker_not_configured")
    )
