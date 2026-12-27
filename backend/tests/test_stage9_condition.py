import pytest

from app.mission.condition import ConditionError, MissionConditionEvaluator


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [
        ("equals", 3, True),
        ("not_equals", 4, True),
        ("gt", 2, True),
        ("gte", 3, True),
        ("lt", 4, True),
        ("lte", 3, True),
        ("contains", "risk", True),
        ("exists", True, True),
        ("count_gt", 1, True),
    ],
)
def test_structured_condition_operators(operator, value, expected) -> None:
    facts = {"risk_count": 3, "labels": ["risk", "slope"]}
    fact_ref = "labels" if operator in {"contains", "count_gt"} else "risk_count"
    result = MissionConditionEvaluator().evaluate(
        {"operator": operator, "fact_ref": fact_ref, "value": value}, facts
    )
    assert result.matched is expected


def test_condition_evaluator_rejects_eval_and_missing_facts() -> None:
    evaluator = MissionConditionEvaluator()
    with pytest.raises(ConditionError):
        evaluator.evaluate({"operator": "eval", "fact_ref": "x", "value": "1"}, {"x": 1})
    with pytest.raises(ConditionError):
        evaluator.evaluate({"operator": "exists", "fact_ref": "missing"}, {"x": 1})
