from app.platform.outbox import runner


def test_outbox_runner_exposes_single_batch_entrypoint(monkeypatch) -> None:
    class FakeDispatcher:
        def dispatch_once(self, *, limit: int) -> int:
            assert limit == 7
            return 3

    monkeypatch.setattr(runner, "build_dispatcher", lambda: FakeDispatcher())
    assert runner.run_once(limit=7) == 3
