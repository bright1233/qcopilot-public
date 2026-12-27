"""Verify the protected planning-to-workbench draft handoff.

This is an API-level companion to the browser workbench flow.  It exercises
the durable seam that a real browser uses: planning returns an audit ID,
the workbench puts it into the definition and draft request, autosave bumps
the revision, and a saved version keeps the same provenance metadata.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from run_windows import load_env_file  # noqa: E402

DEFAULT_API = "http://127.0.0.1:8002/api/v1"


class ProbeError(RuntimeError):
    pass


def request(
    api: str,
    method: str,
    path: str,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"{api}{path}", data=body, headers=headers, method=method),
            timeout=120,
        ) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise ProbeError(f"HTTP {exc.code} {method} {path}: {detail}") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("QCOPILOT_STAGE2_API", DEFAULT_API))
    parser.add_argument(
        "--env-file",
        default=os.environ.get("QCOPILOT_STAGE2_ENV_FILE", str(BACKEND / ".env.local")),
    )
    parser.add_argument(
        "--identifier",
        default=os.environ.get("E2E_IDENTIFIER", "admin"),
        help="login identifier; use the isolated E2E user for acceptance",
    )
    parser.add_argument(
        "--password-env",
        default=os.environ.get("E2E_PASSWORD_ENV", "QCOPILOT_TEST_ADMIN_PASSWORD"),
        help="environment variable containing the login password",
    )
    args = parser.parse_args()
    if Path(args.env_file).is_file():
        load_env_file(args.env_file)
    password = os.environ.get(args.password_env)
    if not password:
        raise SystemExit(f"No password found in {args.password_env} or the selected env file")

    login = request(
        args.api,
        "POST",
        "/auth/login",
        payload={"identifier": args.identifier, "password": password, "remember": False},
    )
    token = str(login["data"]["access_token"])
    project_id = "project_001"
    selected_layers = [
        {"id": "stage75_dem", "project_id": project_id, "layer_type": "raster"},
        {"id": "stage75_faults", "project_id": project_id, "layer_type": "vector"},
    ]
    plan = request(
        args.api,
        "POST",
        "/workflows/plan",
        token,
        {
            "goal": "阶段二交接：先裁剪 DEM，再计算坡度",
            "project_id": project_id,
            "conversation_id": "stage2-workflow-handoff-probe",
            "selected_layers": selected_layers,
        },
    )["data"]
    if plan.get("status") != "ready" or not plan.get("workflow"):
        raise ProbeError(
            "planning did not return an executable definition: "
            f"status={plan.get('status')} engine={plan.get('planning_engine')} "
            f"message={plan.get('message')}"
        )
    audit_id = str(plan.get("planning_audit_id") or "")
    if not audit_id:
        raise ProbeError("planning response did not contain planning_audit_id")

    definition = dict(plan["workflow"])
    definition["metadata"] = {
        **(definition.get("metadata") or {}),
        "planning_audit_id": audit_id,
    }
    draft_id = f"stage2_handoff_{int(time.time() * 1000)}"
    created = request(
        args.api,
        "POST",
        "/workflows/drafts",
        token,
        {
            "project_id": project_id,
            "workflow": definition,
            "draft_id": draft_id,
            "planning_audit_id": audit_id,
            "conversation_id": "stage2-workflow-handoff-probe",
        },
    )["data"]
    if created.get("planning_audit_id") != audit_id or created.get("revision") != 1:
        raise ProbeError("created draft did not preserve planning provenance")

    loaded = request(args.api, "GET", f"/workflows/drafts/{draft_id}", token)["data"]
    if loaded.get("planning_audit_id") != audit_id:
        raise ProbeError("draft reload lost planning provenance")

    changed = {**definition, "description": "阶段二交接探针已修改"}
    updated = request(
        args.api,
        "PATCH",
        f"/workflows/drafts/{draft_id}",
        token,
        {"workflow": changed, "expected_revision": 1},
    )["data"]
    if updated.get("revision") != 2 or updated.get("planning_audit_id") != audit_id:
        raise ProbeError("autosave did not preserve revision/provenance")

    saved = request(args.api, "POST", "/workflows", token, changed)["data"]
    workflow_id = str(saved.get("workflow_id") or "")
    if not workflow_id or saved.get("metadata", {}).get("planning_audit_id") != audit_id:
        raise ProbeError("saved workflow version did not preserve planning provenance")
    try:
        request(args.api, "DELETE", f"/workflows/{workflow_id}", token)
    except ProbeError as exc:
        print(f"cleanup_warning: {exc}", file=sys.stderr)

    print(
        json.dumps(
            {
                "status": "passed",
                "planning_audit_id": audit_id,
                "draft_id": draft_id,
                "draft_revision": updated.get("revision"),
                "saved_workflow_id": workflow_id,
                "saved_version": saved.get("version"),
            },
            ensure_ascii=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
