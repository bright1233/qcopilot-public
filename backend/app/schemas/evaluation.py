from typing import Any

from pydantic import BaseModel, Field


class EvaluationMetricRead(BaseModel):
    key: str
    label: str
    passed: int
    total: int
    status: str
    source_file: str


class EvaluationSummaryRead(BaseModel):
    status: str
    generated_at: str | None = None
    metrics: list[EvaluationMetricRead] = Field(default_factory=list)
    runtime_acceptance: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
