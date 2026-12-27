"""Run the protected stage-1 workflow-planning regression matrix.

The matrix proves both sides of the planning contract through the production
HTTP API:

* a goal with no published match is generated from the registered catalog;
* after publishing that generated definition, the same goal reuses it;
* a reuse-first request without its required layers is reported as
  ``needs_input`` instead of silently switching to a different plan;
* every planning response has a durable, readable audit record.

The temporary published workflow is archived in ``finally``.  The script
loads ``backend/.env.local`` by default (Git-ignored) and never prints the
credential or bearer token.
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
DEFAULT_PROJECT = "project_001"
DEFAULT_DEM = "stage75_dem"
DEFAULT_MASK = "stage75_faults"


class ProbeError(RuntimeError):
    pass


def _request(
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
    request = urllib.request.Request(f"{api}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise ProbeError(f"HTTP {exc.code} {method} {path}: {detail}") from exc


def _login(api: str, password: str) -> str:
    result = _request(
        api,
        "POST",
        "/auth/login",
        payload={"identifier": "admin", "password": password, "remember": False},
    )
    try:
        return str(result["data"]["access_token"])
    except (KeyError, TypeError) as exc:
        raise ProbeError("admin login response did not contain an access token") from exc


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise ProbeError(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("QCOPILOT_STAGE1_API", DEFAULT_API))
    parser.add_argument(
        "--project", default=os.environ.get("QCOPILOT_STAGE1_PROJECT", DEFAULT_PROJECT)
    )
    parser.add_argument("--dem", default=os.environ.get("QCOPILOT_STAGE1_DEM_ID", DEFAULT_DEM))
    parser.add_argument("--mask", default=os.environ.get("QCOPILOT_STAGE1_MASK_ID", DEFAULT_MASK))
    parser.add_argument(
        "--env-file",
        default=os.environ.get("QCOPILOT_STAGE1_ENV_FILE", str(BACKEND / ".env.local")),
    )
    args = parser.parse_args()
    if Path(args.env_file).is_file():
        load_env_file(args.env_file)
    password = os.environ.get("QCOPILOT_TEST_ADMIN_PASSWORD")
    if not password:
        raise SystemExit(
            "No admin password found. Set QCOPILOT_TEST_ADMIN_PASSWORD or fill backend/.env.local."
        )

    token = _login(args.api, password)
    selected_layers = [
        {"id": args.dem, "project_id": args.project, "layer_type": "raster"},
        {"id": args.mask, "project_id": args.project, "layer_type": "vector"},
    ]
    goal = "阶段一回归：先裁剪 DEM，再计算坡度"
    temporary_workflow_id: str | None = None
    planning_audit_ids: list[str] = []
    try:
        generated = _request(
            args.api,
            "POST",
            "/workflows/plan",
            token,
            {
                "goal": goal,
                "project_id": args.project,
                "conversation_id": "stage1-planning-regression",
                "selected_layers": selected_layers,
            },
        )["data"]
        _assert(generated.get("status") == "ready", "generated case did not become ready")
        _assert(generated.get("source") == "generated", "first case was not generated")
        _assert(generated.get("workflow"), "generated case has no workflow definition")
        planning_audit_ids.append(str(generated["planning_audit_id"]))

        definition = dict(generated["workflow"])
        temporary_workflow_id = f"stage1_regression_{int(time.time() * 1000)}"
        definition["workflow_id"] = temporary_workflow_id
        definition["name"] = "Stage 1 planning regression fixture"
        saved = _request(args.api, "POST", "/workflows", token, definition)["data"]
        _assert(
            saved.get("workflow_id") == temporary_workflow_id,
            "temporary workflow was not saved",
        )

        published = _request(
            args.api, "POST", f"/workflows/{temporary_workflow_id}/publish", token
        )["data"]
        _assert(published.get("status") == "published", "temporary workflow was not published")

        reused = _request(
            args.api,
            "POST",
            "/workflows/plan",
            token,
            {
                "goal": goal,
                "project_id": args.project,
                "conversation_id": "stage1-planning-regression-reuse",
                "selected_layers": selected_layers,
            },
        )["data"]
        _assert(reused.get("status") == "ready", "reuse case did not become ready")
        _assert(reused.get("source") == "reused", "published match was not reused")
        _assert(
            reused.get("reused_workflow_id") == temporary_workflow_id,
            "reuse case selected an unexpected workflow",
        )
        _assert(
            reused.get("workflow", {}).get("workflow_id") != temporary_workflow_id,
            "reuse result was not returned as an editable copy",
        )
        planning_audit_ids.append(str(reused["planning_audit_id"]))

        missing = _request(
            args.api,
            "POST",
            "/workflows/plan",
            token,
            {
                "goal": goal,
                "project_id": args.project,
                "conversation_id": "stage1-planning-regression-missing-input",
                # Keep the DEM so operation matching remains raster-aware;
                # omit the polygon mask to exercise the needs_input branch.
                "selected_layers": selected_layers[:1],
            },
        )["data"]
        _assert(missing.get("status") == "needs_input", "missing layer case was not blocked")
        _assert(missing.get("source") == "reused", "missing layer case changed source")
        _assert(
            missing.get("reused_workflow_id") == temporary_workflow_id,
            "missing layer case lost the selected reusable workflow",
        )
        planning_audit_ids.append(str(missing["planning_audit_id"]))

        audits = _request(args.api, "GET", f"/workflows/planning/audits/{args.project}", token)[
            "data"
        ]
        audit_ids = {str(item.get("audit_id")) for item in audits}
        _assert(
            set(planning_audit_ids).issubset(audit_ids), "planning audits were not durable/readable"
        )
        print(
            json.dumps(
                {
                    "status": "passed",
                    "generated_source": generated.get("source"),
                    "reused_source": reused.get("source"),
                    "missing_input_status": missing.get("status"),
                    "temporary_workflow_id": temporary_workflow_id,
                    "planning_audit_ids": planning_audit_ids,
                    "audit_count": len(audits),
                },
                ensure_ascii=True,
                indent=2,
            )
        )
    finally:
        if temporary_workflow_id:
            try:
                _request(args.api, "DELETE", f"/workflows/{temporary_workflow_id}", token)
            except ProbeError as exc:
                print(f"cleanup_warning: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
