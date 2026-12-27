"""Long-running transactional-outbox dispatcher process."""

from __future__ import annotations

import logging
import os
import time

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.platform.jobs.worker import CeleryJobClient, WorkerConfig
from app.platform.outbox.dispatcher import OutboxDispatcher

logger = logging.getLogger(__name__)


def build_dispatcher(*, settings: Settings | None = None) -> OutboxDispatcher:
    """Create a dispatcher with the same DB and queue configuration as workers."""

    config = settings or get_settings()

    from sqlalchemy.orm import sessionmaker

    engine = build_engine(config.database_url, settings=config)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    client = CeleryJobClient(
        WorkerConfig(
            broker_url=config.celery_broker_url,
            default_queue=config.celery_default_queue,
            qgis_queue=config.celery_qgis_queue,
        )
    )
    return OutboxDispatcher(session_factory, client)


def run_once(*, limit: int = 50, settings: Settings | None = None) -> int:
    dispatcher = build_dispatcher() if settings is None else build_dispatcher(settings=settings)
    return dispatcher.dispatch_once(limit=limit)


def main() -> None:
    config = get_settings()
    interval = max(1.0, float(os.getenv("QCOPILOT_OUTBOX_POLL_SECONDS", "2")))
    limit = max(1, int(os.getenv("QCOPILOT_OUTBOX_BATCH_SIZE", "50")))
    logger.info("starting transactional outbox dispatcher", extra={"interval": interval})
    dispatcher = build_dispatcher(settings=config)
    while True:
        try:
            delivered = dispatcher.dispatch_once(limit=limit)
            if delivered:
                logger.info("dispatched outbox messages", extra={"count": delivered})
        except Exception:
            logger.exception("outbox dispatch loop failed; retrying")
        time.sleep(interval)


if __name__ == "__main__":
    main()
