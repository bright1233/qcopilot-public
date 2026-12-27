from pathlib import Path


def test_postgres_event_history_has_a_hard_batch_limit() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "repositories" / "postgres.py"
    ).read_text(encoding="utf-8")
    assert "MAX_TASK_EVENTS = 5_000" in source
    assert ".limit(MAX_TASK_EVENTS)" in source
