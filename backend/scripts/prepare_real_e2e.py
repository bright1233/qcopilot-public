"""Prepare or clean the isolated real-browser E2E user.

The script deliberately uses a deterministic test-user ID and never changes
the existing administrator account.  The password is read only from the
process environment and is never printed or persisted.

Run from ``backend`` so the repository loads ``backend/.env``:

    $env:E2E_ADMIN_PASSWORD = 'temporary-password'
    python scripts/prepare_real_e2e.py prepare
    python scripts/prepare_real_e2e.py clean
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.auth import hash_password  # noqa: E402
from app.repositories.factory import governance_repository  # noqa: E402

USER_ID = os.environ.get("E2E_USER_ID", "e2e_real_user")
USER_NAME = os.environ.get("E2E_USER_NAME", "e2e-real-user")
USER_EMAIL = os.environ.get("E2E_USER_EMAIL", "e2e-real-user@qcopilot.local")
PROJECT_IDS = tuple(
    item.strip()
    for item in os.environ.get("E2E_PROJECT_IDS", "project_001").split(",")
    if item.strip()
)


def _prepare() -> dict[str, object]:
    password = os.environ.get("E2E_ADMIN_PASSWORD") or os.environ.get(
        "QCOPILOT_TEST_ADMIN_PASSWORD"
    )
    if not password or len(password) < 8:
        raise SystemExit("E2E_ADMIN_PASSWORD must contain at least 8 characters")
    user = governance_repository.upsert_auth_user(
        user_id=USER_ID,
        name=USER_NAME,
        email=USER_EMAIL,
        role="普通用户",
        password_hash=hash_password(password),
    )
    memberships = []
    for project_id in PROJECT_IDS:
        member = governance_repository.upsert_project_member(project_id, USER_ID, "owner")
        if member is None:
            raise RuntimeError(f"E2E project does not exist: {project_id}")
        memberships.append(member)
    return {"status": "prepared", "user": user, "projects": memberships}


def _clean() -> dict[str, object]:
    removed = [
        project_id
        for project_id in PROJECT_IDS
        if governance_repository.remove_project_member(project_id, USER_ID)
    ]
    archived = governance_repository.archive_user(USER_ID)
    return {
        "status": "cleaned",
        "user_id": USER_ID,
        "removed_project_ids": removed,
        "archived": archived is not None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "clean"))
    args = parser.parse_args()
    result = _prepare() if args.action == "prepare" else _clean()
    print(json.dumps(result, ensure_ascii=True, indent=2, default=str))


if __name__ == "__main__":
    main()
