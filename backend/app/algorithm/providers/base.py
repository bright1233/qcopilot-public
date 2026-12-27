from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderCapability:
    """A runtime capability exposed by a provider worker."""

    name: str
    available: bool
    version: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ProviderAlgorithm:
    """Provider-side description used during import/draft creation.

    This object is intentionally not executable.  Registration still requires
    a trusted handler and the normal catalog validation/publish gates.
    """

    source_algorithm_id: str
    label: str
    description: str = ""
    provider: str = "unknown"
    provider_version: str | None = None
    input_ports: list[dict[str, Any]] = field(default_factory=list)
    output_ports: list[dict[str, Any]] = field(default_factory=list)
    parameter_schema: dict[str, Any] = field(default_factory=dict)
    documentation_url: str | None = None
    license: str | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class AlgorithmProvider(Protocol):
    name: str

    def capability(self) -> ProviderCapability: ...

    def list_algorithms(self, query: str = "") -> list[ProviderAlgorithm]: ...

    def describe_algorithm(self, source_algorithm_id: str) -> ProviderAlgorithm: ...


class StaticProvider:
    """Small provider implementation for built-in manifests and tests."""

    def __init__(
        self,
        name: str,
        algorithms: list[ProviderAlgorithm] | None = None,
        *,
        version: str | None = None,
        available: bool = True,
        reason: str | None = None,
    ) -> None:
        self.name = name
        self._algorithms = list(algorithms or [])
        self._version = version
        self._available = available
        self._reason = reason

    def capability(self) -> ProviderCapability:
        return ProviderCapability(self.name, self._available, self._version, self._reason)

    def list_algorithms(self, query: str = "") -> list[ProviderAlgorithm]:
        needle = query.strip().lower()
        if not needle:
            return list(self._algorithms)
        return [
            item
            for item in self._algorithms
            if needle in f"{item.source_algorithm_id} {item.label} {item.description}".lower()
        ]

    def describe_algorithm(self, source_algorithm_id: str) -> ProviderAlgorithm:
        for item in self._algorithms:
            if item.source_algorithm_id == source_algorithm_id:
                return item
        raise KeyError(source_algorithm_id)
