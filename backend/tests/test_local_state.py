import pytest

from app.agent.local_state import LocalStateConflict, LocalStateManager


def test_local_state_commits_by_namespace_and_version():
    state = {"agent_local": {}}
    first = LocalStateManager.commit(state, "data_query", {"step_id": "s1"})
    assert first["version"] == 1
    second = LocalStateManager.commit(
        state, "data_query", {"status": "completed"}, expected_version=1
    )
    assert second["version"] == 2
    assert "data_query" in state["agent_local"]


def test_local_state_rejects_stale_commit():
    state = {"agent_local": {}}
    LocalStateManager.commit(state, "gis", {"step_id": "s1"})
    with pytest.raises(LocalStateConflict):
        LocalStateManager.commit(state, "gis", {"step_id": "s2"}, expected_version=0)


def test_local_state_compacts_tool_result():
    compact = LocalStateManager.compact_result(
        {"success": False, "result_type": "error", "error": {"code": "DENIED"}}
    )
    assert compact == {"status": "failed", "result_type": "error", "error_code": "DENIED"}
