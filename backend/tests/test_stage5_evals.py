import pytest

from app.evals.stage5 import run_stage5_evaluations


@pytest.mark.asyncio
async def test_stage5_evaluation_dataset_and_citation_bar() -> None:
    report = await run_stage5_evaluations()
    assert report["dataset"]["rag_questions"] >= 100
    assert report["dataset"]["metadata_filter"] >= 30
    assert report["dataset"]["exact_identifier"] >= 20
    assert report["dataset"]["citation_answers"] >= 50
    assert report["dataset"]["no_answer"] >= 20
    assert report["citation"]["invalid_citation_rate"] == 0
    assert report["exact_identifier"]["hybrid_beats_vector"] is True
    assert report["groundedness"]["no_answer_rate"] == 1
