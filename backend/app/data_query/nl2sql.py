from __future__ import annotations

import json
import re

from app.data_query.plan import DataQueryPlan
from app.data_query.resolver import ResolvedDataContext
from app.data_query.sql import DeterministicSQLBuilder, SQLCandidate
from app.llm.exceptions import LLMError, LLMStructuredOutputError
from app.llm.gateway import LLMGateway, llm_gateway
from app.llm.models import LLMMessage, LLMRequest

_PSYCOPG_PARAMETER = re.compile(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)s")
_COLON_PARAMETER = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")


class NL2SQLGenerator:
    """Hybrid NL2SQL boundary: deterministic V1, guarded LLM extension point."""

    def __init__(self, builder: DeterministicSQLBuilder | None = None) -> None:
        self.builder = builder or DeterministicSQLBuilder()

    def generate(self, plan: DataQueryPlan, context: ResolvedDataContext) -> SQLCandidate:
        return self.builder.build(plan, context)

    async def generate_with_llm(
        self,
        plan: DataQueryPlan,
        context: ResolvedDataContext,
        *,
        gateway: LLMGateway | None = None,
    ) -> SQLCandidate:
        from app.agent.harness import StructuredLLMHarness, canonical_digest

        schema = {
            "data_source_id": context.data_source_id,
            "tables": [table.model_dump() for table in context.tables],
        }
        request = LLMRequest(
            role="planner",
            messages=[
                LLMMessage(
                    role="system",
                    content=(
                        "只根据给定 DataQueryPlan 和 Relevant Schema 输出 SQLCandidate。"
                        "只允许 PostgreSQL SELECT/ WITH SELECT，所有值必须放进 params。"
                    ),
                ),
                LLMMessage(
                    role="user",
                    content=json.dumps(
                        {
                            "plan": plan.model_dump(),
                            "relevant_schema": schema,
                            "allowed_functions": [
                                "ST_Intersects",
                                "ST_Within",
                                "ST_Contains",
                                "ST_DWithin",
                                "ST_Distance",
                                "ST_Transform",
                                "ST_MakeEnvelope",
                                "ST_GeomFromText",
                                "ST_Envelope",
                                "ST_AsGeoJSON",
                            ],
                        },
                        ensure_ascii=False,
                    ),
                ),
            ],
            metadata={"prompt_version": "stage4-nl2sql-v1"},
        )
        active_gateway = gateway or llm_gateway
        model_harness = StructuredLLMHarness(
            gateway=active_gateway,
            agent_id="nl2sql_generator",
            operation_id=canonical_digest(
                {
                    "plan": plan.model_dump(mode="json"),
                    "data_source_id": context.data_source_id,
                    "tables": schema["tables"],
                }
            ),
            project_id=context.data_source_id or "data_query",
            llm_role="planner",
            # One structured attempt plus one explicitly bounded repair/fallback.
            max_llm_calls=2,
            max_duration_seconds=120,
        )
        try:
            candidate = await model_harness.structured(request, SQLCandidate)
        except LLMError:
            try:
                response = await model_harness.chat(
                    request.model_copy(update={"structured_output": None})
                )
                payload = json.loads(active_gateway._extract_json(response.content or ""))
                if isinstance(payload, dict) and isinstance(payload.get("params"), list):
                    sql = str(payload.get("sql", ""))
                    names = _PSYCOPG_PARAMETER.findall(sql)
                    if not names:
                        names = _COLON_PARAMETER.findall(sql)
                    unique_names = list(dict.fromkeys(names))
                    values = payload["params"]
                    if len(unique_names) != len(values):
                        raise ValueError("NL2SQL parameter list does not match SQL placeholders")
                    payload["params"] = dict(zip(unique_names, values, strict=True))
                candidate = SQLCandidate.model_validate(payload)
            except (LLMError, json.JSONDecodeError, TypeError, ValueError) as fallback_error:
                raise LLMStructuredOutputError(
                    "NL2SQL provider did not return a valid SQLCandidate"
                ) from fallback_error
        normalized_sql = _PSYCOPG_PARAMETER.sub(r":\1", candidate.sql)
        return candidate.model_copy(update={"sql": normalized_sql, "generated_by": "llm"})
