"""Readiness probe for the transactional outbox dispatcher."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import build_engine


def main() -> int:
    try:
        settings = get_settings()
        engine = build_engine(settings.database_url, settings=settings)
        with engine.connect() as connection:
            connection.execute(text("select 1"))
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
