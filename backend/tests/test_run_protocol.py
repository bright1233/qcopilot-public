from app.platform.runs import summary_from_mapping


def test_run_protocol_projects_mission_snapshot_without_domain_imports() -> None:
    summary = summary_from_mapping(
        "mission",
        {
            "mission": {"project_id": "project-1"},
            "run": {
                "id": "mission-run-1",
                "status": "running",
                "current_step_id": "step-2",
                "task_id": "task-1",
            },
            "artifacts": [{"id": "artifact-1"}],
        },
    )
    assert summary.id == "mission-run-1"
    assert summary.project_id == "project-1"
    assert summary.current_stage == "step-2"
    assert summary.allowed_actions == ["pause", "cancel"]
    assert summary.artifact_refs == [{"id": "artifact-1"}]


def test_run_protocol_projects_workflow_artifact_map_and_terminal_actions() -> None:
    summary = summary_from_mapping(
        "workflow",
        {
            "id": "workflow-run-1",
            "project_id": "project-2",
            "status": "failed",
            "error_message": "node failed",
            "output_artifacts_json": {"result": {"id": "artifact-2"}},
        },
    )
    assert summary.error == "node failed"
    assert summary.artifact_refs == [{"id": "artifact-2", "key": "result"}]
    assert summary.allowed_actions == ["retry"]
