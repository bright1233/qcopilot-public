from app.agent.router.mode_resolver import ModeResolver


def test_manual_mode_is_not_reclassified() -> None:
    resolved = ModeResolver().resolve("rag")
    assert resolved.effective_mode == "rag"
    assert resolved.is_auto is False


def test_auto_mode_enters_router() -> None:
    resolved = ModeResolver().resolve("auto")
    assert resolved.effective_mode == "auto"
    assert resolved.is_auto is True
