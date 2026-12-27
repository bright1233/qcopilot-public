from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


@lru_cache
def _build_engine(database_url: str, connect_timeout: int):
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": connect_timeout},
    )


def build_engine(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
    connect_timeout: int | None = None,
):
    config = settings or get_settings()
    return _build_engine(
        database_url or config.database_url,
        connect_timeout if connect_timeout is not None else config.database_connect_timeout,
    )


build_engine.cache_clear = _build_engine.cache_clear


def get_db() -> Generator[Session, None, None]:
    engine = build_engine()
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
