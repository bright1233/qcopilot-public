from app.evals.stage7 import run_stage7_evaluations


def test_stage7_evaluation_minimums_and_zero_grounding_error_rates() -> None:
    result = run_stage7_evaluations()

    assert result["all_gates_passed"] is True
    assert result["numeric_claims"]["unsupported_numeric_claim_rate"] == 0
    assert result["citation"]["invalid_citation_rate"] == 0
