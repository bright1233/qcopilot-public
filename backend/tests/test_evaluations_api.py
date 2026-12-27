from types import SimpleNamespace

import pytest

from app.api.v1 import evaluations


@pytest.mark.asyncio
async def test_evaluation_summary_reads_persisted_evidence(monkeypatch, tmp_path):
    root = tmp_path
    stage9 = root / "backend/runtime/stage9/evidence"
    stage95 = root / "runtime/stage95/evidence"
    stage9.mkdir(parents=True)
    stage95.mkdir(parents=True)
    (stage9 / "stage9-evaluation.json").write_text(
        '{"status":"REAL_ENV_PASS","created_at":"2026-08-28T00:00:00Z",'
        '"routing":{"passed":100,"total":100}}',
        encoding="utf-8",
    )
    (stage95 / "stage95-final-acceptance.json").write_text(
        '{"status":"REAL_ENV_PASS","generated_at":"2026-08-28T00:00:00Z",'
        '"items":[{"status":"REAL_ENV_PASS"}]}',
        encoding="utf-8",
    )
    monkeypatch.setattr(evaluations, "_project_root", lambda: root)

    response = await evaluations.get_evaluation_summary(
        SimpleNamespace(state=SimpleNamespace(request_id="req_test"))
    )

    assert response.data.status == "REAL_ENV_PASS"
    assert response.data.metrics[0].passed == 100
    assert response.data.runtime_acceptance["total"] == 1


@pytest.mark.asyncio
async def test_evaluation_summary_does_not_claim_pass_without_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(evaluations, "_project_root", lambda: tmp_path)

    response = await evaluations.get_evaluation_summary(
        SimpleNamespace(state=SimpleNamespace(request_id="req_test"))
    )

    assert response.data.status == "UNAVAILABLE"
    assert response.data.metrics == []
