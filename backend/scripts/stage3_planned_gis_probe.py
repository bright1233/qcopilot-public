"""Exercise planned DAGs through the protected API and GIS workers.

This probe is intentionally smaller than the full browser gate: it proves the
planner-produced definition (generated once, then reused after publication)
can be accepted by the same execute endpoint and produce project layers.  It
does not construct a replacement DAG in the test body.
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
PROJECT_ID = "project_001"
LAYERS = [
    {"id": "stage75_dem", "project_id": PROJECT_ID, "layer_type": "raster"},
    {"id": "stage75_au_anomaly", "project_id": PROJECT_ID, "layer_type": "vector"},
]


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


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise ProbeError(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("QCOPILOT_STAGE3_API", DEFAULT_API))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument(
        "--env-file",
        default=os.environ.get("QCOPILOT_STAGE3_ENV_FILE", str(BACKEND / ".env.local")),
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
    if args.rounds < 2:
        raise SystemExit("--rounds must be at least 2 to cover generated and reused plans")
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
    # Keep the fixture isolated from prior probe runs.  The planner is expected
    # to reuse a published match on the second request, but must start from a
    # genuinely generated plan on the first request.
    goal = f"阶段三实算回归 {int(time.time() * 1000)}：先裁剪 DEM，再计算坡度，最后重分类"
    fixture_id: str | None = None
    plans: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    try:
        first = request(
            args.api,
            "POST",
            "/workflows/plan",
            token,
            {
                "goal": goal,
                "project_id": PROJECT_ID,
                "conversation_id": "stage3-planned-gis-probe-generated",
                "selected_layers": LAYERS,
            },
        )["data"]
        assert_true(
            first.get("status") == "ready" and first.get("workflow"),
            f"generated planning failed: {first.get('status')} {first.get('message')}",
        )
        assert_true(first.get("source") == "generated", "first plan did not use generated source")
        plans.append(first)

        definition = dict(first["workflow"])
        fixture_id = f"stage3_planned_fixture_{int(time.time() * 1000)}"
        definition["workflow_id"] = fixture_id
        definition["name"] = "Stage 3 planner GIS fixture"
        saved = request(args.api, "POST", "/workflows", token, definition)["data"]
        assert_true(saved.get("workflow_id") == fixture_id, "planner definition was not saved")
        published = request(args.api, "POST", f"/workflows/{fixture_id}/publish", token)["data"]
        assert_true(published.get("status") == "published", "planner fixture was not published")

        reused = request(
            args.api,
            "POST",
            "/workflows/plan",
            token,
            {
                "goal": goal,
                "project_id": PROJECT_ID,
                "conversation_id": "stage3-planned-gis-probe-reused",
                "selected_layers": LAYERS,
            },
        )["data"]
        assert_true(
            reused.get("status") == "ready" and reused.get("workflow"),
            f"reuse planning failed: {reused.get('status')} {reused.get('message')}",
        )
        assert_true(reused.get("source") == "reused", "published planner fixture was not reused")
        assert_true(reused.get("reused_workflow_id") == fixture_id, "unexpected reused workflow")
        plans.append(reused)

        for index in range(args.rounds):
            plan = plans[0] if index == 0 else plans[1]
            # The first round intentionally executes the saved/published
            # definition; subsequent rounds execute the planner's editable
            # reuse copy.  Both definitions originate from the planner.
            execute_definition = saved if index == 0 else plan["workflow"]
            accepted = request(
                args.api,
                "POST",
                "/workflows/execute",
                token,
                {
                    "workflow": execute_definition,
                    "project_id": PROJECT_ID,
                    "selected_layers": LAYERS,
                    "input_values": {},
                    "confirmed": True,
                },
            )["data"]
            run_id = str(accepted.get("run_id") or "")
            assert_true(run_id, "execute response did not contain run_id")
            deadline = time.monotonic() + 240
            run: dict[str, Any] = accepted
            while time.monotonic() < deadline:
                run = request(args.api, "GET", f"/workflow-runs/{run_id}", token)["data"]
                if run.get("status") in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(1)
            assert_true(run.get("status") == "completed", f"run {run_id} ended {run.get('status')}")
            assert_true(bool(run.get("layers")), f"run {run_id} produced no project layers")
            assert_true(
                all(
                    value in {"completed", "success"}
                    for value in (run.get("node_statuses") or {}).values()
                ),
                f"run {run_id} has incomplete node statuses",
            )
            runs.append(
                {
                    "run_id": run_id,
                    "status": run.get("status"),
                    "workflow_id": run.get("workflow_id"),
                    "workflow_version": run.get("workflow_version"),
                    "layer_count": len(run.get("layers") or []),
                    "node_statuses": run.get("node_statuses"),
                }
            )

        print(
            json.dumps(
                {
                    "status": "passed",
                    "generated_audit_id": first.get("planning_audit_id"),
                    "reused_audit_id": reused.get("planning_audit_id"),
                    "reused_workflow_id": fixture_id,
                    "rounds": runs,
                },
                ensure_ascii=True,
                indent=2,
            )
        )
    finally:
        if fixture_id:
            try:
                request(args.api, "DELETE", f"/workflows/{fixture_id}", token)
            except ProbeError as exc:
                print(f"cleanup_warning: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
