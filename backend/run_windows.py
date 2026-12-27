"""Windows-friendly Uvicorn launcher for QCopilot.

Uvicorn's default Windows event loop is ProactorEventLoop.  The PostgreSQL
LangGraph checkpointer uses psycopg's async API, so the PostgreSQL runtime is
started explicitly with the selector-compatible asyncio loop.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path


def load_env_file(path: str) -> None:
    """Load a small dotenv file before importing the application settings.

    The process environment always wins.  This keeps production startup
    deterministic without printing or copying secrets into logs.
    """

    env_path = Path(path)
    if not env_path.is_file():
        raise FileNotFoundError(f"environment file not found: {env_path}")
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def selector_loop_factory(*, use_subprocess: bool = False) -> asyncio.AbstractEventLoop:
    """Return a selector loop even though Uvicorn normally chooses Proactor."""

    del use_subprocess
    return asyncio.SelectorEventLoop()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument(
        "--profile",
        choices=("production", "development"),
        default="production",
        help="production is fail-closed; use development only for explicit demo work.",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="explicit dotenv file loaded before application settings; process variables win.",
    )
    args = parser.parse_args()

    if args.env_file:
        load_env_file(args.env_file)

    if args.profile == "production":
        production_defaults = {
            "APP_ENV": "production",
            "DEBUG": "false",
            "QCOPILOT_RUNTIME_PROFILE": "production",
            "QCOPILOT_REPOSITORY": "postgres",
            "QCOPILOT_WORKFLOW_PERSISTENCE": "postgres",
            "QCOPILOT_WORKFLOW_EXECUTOR": "celery",
            "LANGGRAPH_CHECKPOINTER": "postgres",
            "QCOPILOT_LLM_MODE": "real",
            "LLM_FALLBACK_ENABLED": "false",
            "QCOPILOT_REAL_FALLBACK_ENABLED": "true",
            "QCOPILOT_FALLBACK_PROVIDER": "deepseek",
            "QCOPILOT_LLM_ROUTER_TIMEOUT_SECONDS": "10",
            "QCOPILOT_AUTH_REQUIRED": "true",
            "FRONTEND_ORIGINS": "http://localhost:5173,http://127.0.0.1:5177",
        }
        for key, value in production_defaults.items():
            os.environ.setdefault(key, value)
    else:
        os.environ.setdefault("QCOPILOT_RUNTIME_PROFILE", "development")

    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        loop="run_windows:selector_loop_factory",
    )


if __name__ == "__main__":
    main()
