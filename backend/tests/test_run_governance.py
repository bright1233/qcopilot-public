from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.main import app
from app.platform.runs.reconciler import RunReconciler


def test_explicit_lease_controls_workflow_expiry() -> None:
    now = datetime.now(UTC)
    expired = SimpleNamespace(
        lease_expires_at=now - timedelta(seconds=1),
        heartbeat_at=now,
        started_at=now,
        created_at=now,
        timeout_seconds=3600,
    )
    active = SimpleNamespace(
        lease_expires_at=now + timedelta(seconds=60),
        heartbeat_at=now - timedelta(days=1),
        started_at=now - timedelta(days=1),
        created_at=now - timedelta(days=1),
        timeout_seconds=60,
    )

    assert RunReconciler._workflow_expired(expired, now) is True
    assert RunReconciler._workflow_expired(active, now) is False


def test_legacy_task_uses_configured_timeout() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        lease_expires_at=None,
        heartbeat_at=None,
        started_at=now - timedelta(minutes=31),
        updated_at=now - timedelta(minutes=31),
        created_at=now - timedelta(minutes=31),
        timeout_seconds=1800,
    )

    assert RunReconciler._task_expired(task, now) is True


def test_run_governance_routes_are_registered() -> None:
    paths = set(app.openapi().get("paths", {}))

    assert "/api/v1/system/run-governance" in paths
    assert "/api/v1/system/run-governance/reconcile" in paths
