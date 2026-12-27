"""Run and persist the Stage 9.5 final Backend/Frontend regression."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"


def _run(
    command: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None
) -> dict:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        return {
            "command": command,
            "exit_code": result.returncode,
            "status": "PASS" if result.returncode == 0 else "FAIL",
            "output_tail": output[-4000:],
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": command,
            "exit_code": None,
            "status": "TIMEOUT",
            "output_tail": str(exc)[-4000:],
        }


def _endpoint(path: str) -> dict:
    url = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002") + path
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return {"status_code": response.status, "body": json.loads(response.read())}
    except urllib.error.HTTPError as exc:
        return {"status_code": exc.code, "body": json.loads(exc.read())}


def main() -> None:
    # Unit tests have an explicit in-process memory/local contract.  Keep that
    # isolated from the production Postgres/Celery environment used by the
    # live endpoint and recovery checks below.
    test_env = os.environ.copy()
    for key in ("DATABASE_URL", "STAGE4_DATABASE_URL", "REPORT_DATABASE_URL"):
        test_env.pop(key, None)
    test_env.update(
        {
            "QCOPILOT_REPOSITORY": "memory",
            "QCOPILOT_WORKFLOW_PERSISTENCE": "memory",
            "QCOPILOT_WORKFLOW_EXECUTOR": "local",
            "LANGGRAPH_CHECKPOINTER": "memory",
        }
    )
    backend = [
        _run(["ruff", "check", "."], BACKEND, 180),
        _run(["python", "-m", "pytest", "-q"], BACKEND, 900, env=test_env),
    ]
    frontend = [
        _run(["npm.cmd", "run", "type-check"], ROOT, 300),
        _run(["npm.cmd", "run", "lint"], ROOT, 300),
        _run(["npm.cmd", "run", "build"], ROOT, 300),
    ]
    mypy = (
        _run(["mypy", "app"], BACKEND, 300)
        if shutil.which("mypy")
        else {"status": "NOT_INSTALLED", "command": ["mypy", "app"]}
    )
    alembic = _run(["alembic", "current"], BACKEND, 120)
    endpoints = {path: _endpoint(path) for path in ("/health", "/ready", "/capability")}
    payload = {
        "status": "REAL_ENV_PASS"
        if all(item["status"] == "PASS" for item in backend + frontend + [alembic])
        and endpoints["/health"]["status_code"] == 200
        and endpoints["/ready"]["body"].get("platform", {}).get("status") == "ready"
        else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "backend": backend,
        "frontend": frontend,
        "mypy": mypy,
        "alembic": alembic,
        "endpoints": endpoints,
        "runtime_contract_version": endpoints["/ready"]["body"].get("readiness_contract_version"),
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    (EVIDENCE / "stage95-final-regression.json").write_text(output, encoding="utf-8")
    (EVIDENCE / "stage95-baseline.json").write_text(output, encoding="utf-8")
    print(
        json.dumps(
            {
                "status": payload["status"],
                "backend": [item["status"] for item in backend],
                "frontend": [item["status"] for item in frontend],
                "alembic": alembic["status"],
                "mypy": mypy["status"],
                "platform": endpoints["/ready"]["body"].get("platform"),
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
