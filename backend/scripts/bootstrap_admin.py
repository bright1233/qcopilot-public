"""Create or rotate the first real QCopilot administrator account."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.auth import PASSWORD_MIN_LENGTH, hash_password  # noqa: E402
from app.repositories.governance import GovernanceRepository  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", default="user_admin")
    parser.add_argument("--name", default="admin")
    parser.add_argument("--email", default="admin@qcopilot.local")
    parser.add_argument("--role", default="系统管理员")
    args = parser.parse_args()

    password = os.environ.get("QCOPILOT_BOOTSTRAP_ADMIN_PASSWORD")
    if password:
        confirmation = password
    else:
        password = getpass.getpass(
            f"Initial administrator password (min {PASSWORD_MIN_LENGTH} chars): "
        )
        confirmation = getpass.getpass("Repeat administrator password: ")
    if password != confirmation:
        raise SystemExit("password confirmation does not match")

    repository = GovernanceRepository()
    repository.upsert_auth_user(
        user_id=args.user_id,
        name=args.name,
        email=args.email,
        role=args.role,
        password_hash=hash_password(password),
    )
    print(f"administrator ready: {args.user_id} ({args.email})")


if __name__ == "__main__":
    main()
