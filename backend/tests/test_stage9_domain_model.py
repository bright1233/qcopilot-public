from app.db.models import (
    Mission,
    MissionArtifact,
    MissionConfirmation,
    MissionConflict,
    MissionContextItem,
    MissionCostRecord,
    MissionDecision,
    MissionDelegation,
    MissionEvent,
    MissionEvidence,
    MissionRun,
    MissionStep,
    MissionStepRun,
)


def test_stage9_mission_tables_are_registered() -> None:
    expected = {
        "missions",
        "mission_runs",
        "mission_steps",
        "mission_step_runs",
        "mission_delegations",
        "mission_context_items",
        "mission_evidence",
        "mission_decisions",
        "mission_conflicts",
        "mission_artifacts",
        "mission_confirmations",
        "mission_events",
        "mission_cost_records",
    }
    actual = {
        item.__tablename__
        for item in (
            Mission,
            MissionRun,
            MissionStep,
            MissionStepRun,
            MissionDelegation,
            MissionContextItem,
            MissionEvidence,
            MissionDecision,
            MissionConflict,
            MissionArtifact,
            MissionConfirmation,
            MissionEvent,
            MissionCostRecord,
        )
    }
    assert actual == expected


def test_mission_domain_has_persistent_scope_and_recovery_fields() -> None:
    mission_columns = set(Mission.__table__.columns.keys())
    run_columns = set(MissionRun.__table__.columns.keys())
    step_run_columns = set(MissionStepRun.__table__.columns.keys())
    delegation_columns = set(MissionDelegation.__table__.columns.keys())
    assert {"project_id", "organization_id", "owner_user_id", "status"} <= mission_columns
    assert {"mission_id", "status", "plan_version", "current_step_id"} <= run_columns
    assert {"delegation_id", "attempt"} <= step_run_columns
    assert {"step_run_id", "attempt", "retry_policy_json"} <= delegation_columns


def test_mission_event_sequence_is_scoped_to_a_run() -> None:
    indexes = {index.name: index for index in MissionEvent.__table__.indexes}
    sequence_index = indexes["uq_mission_events_run_sequence"]
    assert sequence_index.unique is True
    assert [column.name for column in sequence_index.columns] == ["mission_run_id", "sequence"]
