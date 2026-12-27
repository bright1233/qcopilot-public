"""Authenticated production probe for workflow planning and its audit trail.

This probe is intentionally non-destructive: planning creates no executable
workflow version and only records the redacted planning audit.  It requires an
existing test/admin password because the planning and audit endpoints are
protected by project authorization.

Run from ``backend`` with a one-time environment variable::

    $env:QCOPILOT_TEST_ADMIN_PASSWORD = '...'
    python scripts/stage9_workflow_planning_probe.py

For repeated local use, store the password in the current Windows user's
credential manager instead of persisting it in a repository file::

    python -c "import getpass,keyring; keyring.set_password(
    'QCopilot.Stage9Probe', 'admin', getpass.getpass('Password: '))"
    python scripts/stage9_workflow_planning_probe.py

For a local-only dotenv file, create the Git-ignored ``backend/.env.local``
with ``QCOPILOT_TEST_ADMIN_PASSWORD=...`` or pass ``--env-file`` explicitly.
Do not put this credential in ``backend/.env.production``.

The environment variable remains an explicit override for CI or isolated
test environments. The credential-manager target can be changed with
``QCOPILOT_STAGE9_CREDENTIAL_TARGET``.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from run_windows import load_env_file  # noqa: E402

API = "http://127.0.0.1:8002/api/v1"
PROJECT_ID = "project_001"
DEM_ID = "stage75_dem"
MASK_ID = "stage75_faults"
CREDENTIAL_SERVICE = "QCopilot.Stage9Probe"


def _refresh_config() -> None:
    global API, PROJECT_ID, DEM_ID, MASK_ID, CREDENTIAL_SERVICE
    API = os.environ.get("QCOPILOT_STAGE9_API", API)
    PROJECT_ID = os.environ.get("QCOPILOT_STAGE9_PROJECT", PROJECT_ID)
    DEM_ID = os.environ.get("QCOPILOT_STAGE9_DEM_ID", DEM_ID)
    MASK_ID = os.environ.get("QCOPILOT_STAGE9_MASK_ID", MASK_ID)
    CREDENTIAL_SERVICE = os.environ.get(
        "QCOPILOT_STAGE9_CREDENTIAL_TARGET", CREDENTIAL_SERVICE
    )


def _request(method: str, path: str, token: str, payload: dict[str, Any] | None = None) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload else None
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    if body:
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"{API}{path}", data=body, headers=headers, method=method),
            timeout=120,
        ) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {path}: {detail}") from exc


def _login(password: str) -> str:
    payload = json.dumps(
        {"identifier": "admin", "password": password, "remember": False},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{API}/auth/login",
        data=payload,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return str(json.loads(response.read())["data"]["access_token"])
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"admin login failed: HTTP {exc.code}") from exc


def _load_password() -> str | None:
    """Load the probe password without requiring it to live in the repo."""

    password = os.environ.get("QCOPILOT_TEST_ADMIN_PASSWORD")
    if password:
        return password
    try:
        import keyring  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        return keyring.get_password(CREDENTIAL_SERVICE, "admin")
    except Exception:
        # A missing/unavailable OS keyring should produce the same actionable
        # message as a missing credential, without exposing backend details.
        return None


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=os.environ.get("QCOPILOT_STAGE9_ENV_FILE", ""),
        help="dotenv file; defaults to backend/.env.local when that file exists",
    )
    args = parser.parse_args()
    env_file = args.env_file or str(BACKEND / ".env.local")
    if Path(env_file).is_file():
        load_env_file(env_file)
    _refresh_config()

    password = _load_password()
    if not password:
        raise SystemExit(
            "No admin password found. Set QCOPILOT_TEST_ADMIN_PASSWORD or store "
            f"the password in the Windows credential manager under "
            f"service={CREDENTIAL_SERVICE!r}, username='admin'."
        )
    token = _login(password)
    planning = _request(
        "POST",
        "/workflows/plan",
        token,
        {
            "goal": "先裁剪 DEM，再计算坡度",
            "project_id": PROJECT_ID,
            "conversation_id": "stage9-planning-probe",
            "selected_layers": [
                {"id": DEM_ID, "project_id": PROJECT_ID, "layer_type": "raster"},
                {"id": MASK_ID, "project_id": PROJECT_ID, "layer_type": "vector"},
            ],
        },
    )
    data = planning["data"]
    if not data.get("planning_audit_id"):
        raise RuntimeError("planning response did not include planning_audit_id")
    if data.get("status") == "ready" and not data.get("workflow"):
        raise RuntimeError("ready planning response has no WorkflowDefinition")
    audits = _request("GET", f"/workflows/planning/audits/{PROJECT_ID}", token)["data"]
    matching = [item for item in audits if item.get("audit_id") == data["planning_audit_id"]]
    if not matching:
        raise RuntimeError("planning audit was not readable after planning")
    print(
        json.dumps(
            {
                "status": data.get("status"),
                "source": data.get("source"),
                "planning_audit_id": data["planning_audit_id"],
                "repair_attempts": data.get("repair_attempts", 0),
                "audit_count": len(audits),
            },
            ensure_ascii=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
