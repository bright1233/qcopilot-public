from collections.abc import Callable
from functools import lru_cache
from typing import Any

from app.core.config import Settings, get_settings
from app.repositories.governance import GovernanceRepository
from app.repositories.mock import mock_repository
from app.repositories.postgres import PostgresRepository


def _build_repository(config: Settings):
    backend = config.repository.lower()
    if config.is_production_runtime and backend != "postgres":
        raise RuntimeError("production runtime requires QCOPILOT_REPOSITORY=postgres")
    if backend == "postgres":
        return PostgresRepository(settings=config)
    if backend != "memory":
        raise ValueError("QCOPILOT_REPOSITORY must be memory or postgres")
    return mock_repository


@lru_cache
def _default_repository():
    return _build_repository(get_settings())


def get_repository(settings: Settings | None = None):
    return _default_repository() if settings is None else _build_repository(settings)


def reset_repository_cache() -> None:
    _default_repository.cache_clear()
    _default_governance_repository.cache_clear()


@lru_cache
def _default_governance_repository():
    return _build_governance_repository(get_settings())


def _build_governance_repository(config: Settings):
    backend = config.repository.lower()
    if config.is_production_runtime and backend != "postgres":
        raise RuntimeError("production runtime requires QCOPILOT_REPOSITORY=postgres")
    if backend == "postgres":
        return GovernanceRepository(settings=config)
    if backend == "memory":
        return mock_repository
    raise ValueError("QCOPILOT_REPOSITORY must be memory or postgres")


def get_governance_repository(settings: Settings | None = None):
    return (
        _default_governance_repository()
        if settings is None
        else _build_governance_repository(settings)
    )


class RepositoryProxy:
    """Resolve repositories lazily while preserving the existing call sites.

    Importing API modules no longer constructs a PostgreSQL engine before the
    application lifespan has started. Tests can still monkeypatch repository
    methods because assignments are delegated to the resolved instance.
    """

    def __init__(self, resolver: Callable[[], Any]) -> None:
        object.__setattr__(self, "_resolver", resolver)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._resolver(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "_resolver":
            object.__setattr__(self, name, value)
            return
        setattr(self._resolver(), name, value)


runtime_repository = RepositoryProxy(get_repository)
governance_repository = RepositoryProxy(get_governance_repository)

# Preserve the cache-clear compatibility used by older operational scripts.
get_repository.cache_clear = _default_repository.cache_clear
get_governance_repository.cache_clear = _default_governance_repository.cache_clear
