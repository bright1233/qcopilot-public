from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import AbstractAsyncContextManager
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _postgres_url(value: str) -> str:
    return value.replace("postgresql+psycopg://", "postgresql://", 1)


def _is_proactor_loop(loop: asyncio.AbstractEventLoop) -> bool:
    """Return whether psycopg async mode is incompatible with this loop."""

    return sys.platform == "win32" and type(loop).__name__ == "ProactorEventLoop"


class CheckpointFactory:
    """Owns the lifecycle and selection of the LangGraph checkpointer."""

    def __init__(
        self,
        mode: str | None = None,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.mode = (mode or self.settings.langgraph_checkpointer).lower()
        self.database_url = database_url or self.settings.database_url
        self._memory = MemorySaver()
        self._postgres_context: AbstractAsyncContextManager[Any] | None = None
        self._postgres: Any = None
        self._loop_name: str | None = None
        self._startup_error: str | None = None

    async def startup(self) -> None:
        if self.mode != "postgres" or self._postgres is not None:
            return
        loop = asyncio.get_running_loop()
        self._loop_name = type(loop).__name__
        self._startup_error = None
        logger.info(
            "langgraph_checkpoint_startup mode=%s loop=%s",
            self.mode,
            self._loop_name,
        )

        if _is_proactor_loop(loop):
            self._startup_error = (
                "PostgreSQL LangGraph checkpoint requires a Windows SelectorEventLoop; "
                "start the backend with backend/run_windows.py"
            )
            raise RuntimeError(self._startup_error)

        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            self._postgres_context = AsyncPostgresSaver.from_conn_string(
                _postgres_url(self.database_url)
            )
            self._postgres = await self._postgres_context.__aenter__()
            await self._postgres.setup()
        except Exception as exc:
            self._startup_error = str(exc)
            raise
        logger.info(
            "langgraph_checkpoint_ready saver=AsyncPostgresSaver loop=%s",
            self._loop_name,
        )

    async def shutdown(self) -> None:
        if self._postgres_context is not None:
            await self._postgres_context.__aexit__(None, None, None)
            self._postgres_context = None
            self._postgres = None

    def create(self):
        if self.mode == "memory":
            return self._memory
        if self.mode == "postgres" and self._postgres is not None:
            return self._postgres
        detail = f": {self._startup_error}" if self._startup_error else ""
        raise RuntimeError(f"Postgres checkpointer has not been started{detail}")

    def diagnostics(self) -> dict[str, Any]:
        if self.mode == "memory":
            return {
                "mode": "memory",
                "status": "ready",
                "saver": "MemorySaver",
                "loop": self._loop_name,
                "error": None,
            }
        return {
            "mode": self.mode,
            "status": "ready" if self._postgres is not None else "unavailable",
            "saver": type(self._postgres).__name__ if self._postgres is not None else None,
            "loop": self._loop_name,
            "error": self._startup_error,
        }

    @staticmethod
    def config(thread_id: str, task_id: str, agent_run_id: str | None = None) -> dict[str, Any]:
        return {
            "configurable": {
                "thread_id": thread_id,
                "task_id": task_id,
                "agent_run_id": agent_run_id or "",
            }
        }
