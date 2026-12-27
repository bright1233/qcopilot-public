from __future__ import annotations

from app.core.config import Settings
from app.memory.release import MemoryReleaseGate


def test_release_gate_supports_stage_progression_and_rollback() -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_candidate_enabled=True,
        memory_vector_enabled=True,
        memory_rollout_stage="readonly",
        memory_rollout_percent=100,
    )
    gate = MemoryReleaseGate(settings)
    assert gate.read_enabled("project_a") is True
    assert gate.candidate_enabled("project_a") is False
    assert gate.vector_enabled("project_a") is False
    assert gate.rollback()["memory_read_enabled"] is False


def test_shadow_stage_does_not_inject_memory() -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_rollout_stage="shadow",
        memory_rollout_percent=100,
    )
    assert MemoryReleaseGate(settings).read_enabled("project_a") is False


def test_release_gate_stage_matrix_is_explicit() -> None:
    expected = {
        "shadow": (False, False, False),
        "readonly": (True, False, False),
        "candidate": (True, True, False),
        "hybrid": (True, True, True),
        "all": (True, True, True),
        "off": (False, False, False),
    }
    for stage, paths in expected.items():
        settings = Settings(
            memory_read_enabled=True,
            memory_candidate_enabled=True,
            memory_vector_enabled=True,
            memory_rollout_stage=stage,
            memory_rollout_percent=100,
        )
        gate = MemoryReleaseGate(settings)
        assert (
            gate.read_enabled("project_a"),
            gate.candidate_enabled("project_a"),
            gate.vector_enabled("project_a"),
        ) == paths


def test_release_gate_project_allowlist_overrides_percentage() -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_rollout_stage="readonly",
        memory_rollout_percent=0,
        memory_rollout_project_ids=["project_canary"],
    )
    gate = MemoryReleaseGate(settings)
    assert gate.project_in_rollout("project_canary") is True
    assert gate.read_enabled("project_canary") is True
    assert gate.project_in_rollout("project_other") is False
    assert gate.read_enabled("project_other") is False


def test_release_gate_cohort_assignment_is_stable() -> None:
    settings = Settings(memory_rollout_percent=37)
    gate = MemoryReleaseGate(settings)
    values = [gate.project_in_rollout("project_stable") for _ in range(10)]
    assert values == [values[0]] * len(values)


def test_release_gate_rollback_disables_every_path() -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_candidate_enabled=True,
        memory_vector_enabled=True,
        memory_rollout_stage="all",
        memory_rollout_percent=100,
    )
    gate = MemoryReleaseGate(settings)
    result = gate.apply_rollback()
    assert result == {
        "memory_read_enabled": False,
        "memory_candidate_enabled": False,
        "memory_vector_enabled": False,
        "stage": "off",
        "reason": "rollback_to_no_memory_injection",
    }
    assert gate.read_enabled("project_a") is False
    assert gate.candidate_enabled("project_a") is False
    assert gate.vector_enabled("project_a") is False
