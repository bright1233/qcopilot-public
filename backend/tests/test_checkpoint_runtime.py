import asyncio

import pytest

from app.agent import checkpoint as checkpoint_module
from app.agent.checkpoint import CheckpointFactory, _is_proactor_loop
from run_windows import selector_loop_factory


def test_windows_launcher_returns_selector_loop() -> None:
    loop = selector_loop_factory()
    try:
        assert isinstance(loop, asyncio.SelectorEventLoop)
    finally:
        loop.close()


def test_proactor_detection_is_platform_scoped() -> None:
    loop = asyncio.new_event_loop()
    try:
        assert _is_proactor_loop(loop) is False
    finally:
        loop.close()


def test_memory_checkpoint_diagnostics_are_explicit() -> None:
    factory = CheckpointFactory(mode="memory")
    assert factory.diagnostics() == {
        "mode": "memory",
        "status": "ready",
        "saver": "MemorySaver",
        "loop": None,
        "error": None,
    }


@pytest.mark.asyncio
async def test_postgres_checkpoint_rejects_proactor_before_connection(monkeypatch) -> None:
    if not hasattr(asyncio, "ProactorEventLoop"):
        pytest.skip("Windows-only loop type is unavailable on this platform")

    monkeypatch.setattr(checkpoint_module.sys, "platform", "win32")
    loop = asyncio.ProactorEventLoop()
    factory = CheckpointFactory(mode="postgres", database_url="postgresql://invalid")

    try:
        monkeypatch.setattr(asyncio, "get_running_loop", lambda: loop)
        with pytest.raises(RuntimeError, match="SelectorEventLoop"):
            await factory.startup()

        assert factory.diagnostics()["status"] == "unavailable"
    finally:
        loop.close()
