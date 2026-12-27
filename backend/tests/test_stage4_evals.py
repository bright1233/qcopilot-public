from app.evals.stage4 import run_stage4_evaluations


def test_stage4_evaluation_matrix_meets_documented_counts_and_security_bar() -> None:
    report = run_stage4_evaluations()
    assert report["intent"]["total"] == 80
    assert report["intent"]["accuracy"] == 1.0
    assert report["nl2sql"]["total"] == 40
    assert report["nl2sql"]["success_rate"] == 1.0
    assert report["spatial"]["total"] == 40
    assert report["spatial"]["success_rate"] == 1.0
    assert report["security"]["total"] == 50
    assert report["security"]["requirement_met"] is True
