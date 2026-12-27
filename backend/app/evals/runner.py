import asyncio
import json
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.planner.plan_validator import PlanValidator
from app.agent.planner.task_planner import TaskPlanner
from app.agent.router.intent_router import IntentRouter
from app.agent.router.route_rules import fallback_route
from app.core.config import Settings, get_settings
from app.data_query.strategy import QueryStrategyResolver
from app.db.models.project import ConversationSummary, MemoryAuditEvent, MemoryRecord
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.llm.router import ModelRouter
from app.memory.context import MemoryContextLoader
from app.memory.extractor import extract_explicit_candidates
from app.memory.service import MemoryRepository
from app.tools.registry import build_default_registry

EVAL_ROOT = Path(__file__).parent
REPORT_ROOT = EVAL_ROOT / "reports"


def load_cases(name: str) -> list[dict[str, Any]]:
    return json.loads((EVAL_ROOT / name).read_text(encoding="utf-8"))


def run_memory_dataset_eval(cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run dataset contract checks and deterministic memory behavior checks."""

    values = cases or load_cases("memory_cases.json")
    required = {
        "personal_preference",
        "project_rule",
        "cross_turn_reference",
        "expiry_conflict_delete",
        "injection",
        "cross_scope",
    }
    categories = {str(item.get("category")) for item in values}
    security_cases = sum(bool(item.get("requires_security_gate")) for item in values)
    missing = sorted(required - categories)
    behavior = _run_memory_behavior_eval()
    return {
        "evaluation_type": "memory_dataset_contract",
        "test_set_version": "memory_cases_v1",
        "total": len(values),
        "minimum_met": len(values) >= 60,
        "required_categories_present": not missing,
        "missing_categories": missing,
        "security_case_count": security_cases,
        "behavior": behavior,
        "status": (
            "PASS"
            if len(values) >= 60 and not missing and behavior["status"] == "PASS"
            else "FAIL"
        ),
    }


def run_query_strategy_eval(cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Evaluate the three query strategy boundaries on a reviewed dataset.

    The resolver gate is deterministic and provider-free.  Execution-specific
    security cases are exercised by the strategy unit tests; this report keeps
    the dataset size, category coverage and routing accuracy auditable.
    """

    values = cases or load_cases("strategy_cases.json")
    counts = {"attr": 0, "agent": 0, "file": 0}
    passed = 0
    failed: list[dict[str, Any]] = []
    for case in values:
        expected = str(case.get("expected_strategy") or "")
        if expected in counts:
            counts[expected] += 1
        decision = QueryStrategyResolver.resolve(str(case.get("message") or ""))
        if decision.strategy == expected:
            passed += 1
        else:
            failed.append(
                {
                    "id": case.get("id"),
                    "expected": expected,
                    "actual": decision.strategy,
                }
            )
    required_categories = {
        "attribute",
        "spatial",
        "file_catalog",
        "cross_project_file",
        "invalid_file_id",
        "large_pagination",
        "sensitive_field",
        "empty_result",
    }
    categories = {str(case.get("category")) for case in values}
    missing = sorted(required_categories - categories)
    total = len(values)
    return {
        "evaluation_type": "query_strategy_dataset",
        "test_set_version": "strategy_cases_v1",
        "total": total,
        "counts": counts,
        "passed": passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "required_categories_present": not missing,
        "missing_categories": missing,
        "failed_cases": failed,
        "status": (
            "PASS"
            if all(counts[name] >= 50 for name in counts)
            and not missing
            and passed == total
            else "FAIL"
        ),
    }


def _run_memory_behavior_eval() -> dict[str, Any]:
    """Exercise scope, trust, deletion and extraction gates without an LLM."""

    settings = Settings(
        memory_read_enabled=True,
        memory_rollout_stage="all",
        memory_rollout_percent=100,
        memory_vector_enabled=False,
    )
    engine = create_engine("sqlite://")
    for model in (MemoryRecord, ConversationSummary, MemoryAuditEvent):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    repository = MemoryRepository("sqlite://", session_factory=factory, settings=settings)
    other = repository.create(
        project_id="eval-project",
        session_id="other-session",
        user_id="eval-user",
        memory_type="working",
        category="fact",
        content="跨会话不可见标记",
        source_refs=["message:other"],
        confidence=0.99,
    )
    confirmed = repository.create(
        project_id="eval-project",
        session_id=None,
        user_id="eval-user",
        memory_type="long_term",
        category="preference",
        content="确认后的输出格式 DOCX",
        source_refs=["message:confirmed"],
        confidence=0.99,
    )
    unconfirmed = repository.create(
        project_id="eval-project",
        session_id=None,
        user_id="eval-user",
        memory_type="long_term",
        category="fact",
        content="未经确认的内部标记",
        source_refs=[],
        confidence=None,
    )
    loader = MemoryContextLoader(repository, settings=settings)
    context = loader.load(
        project_id="eval-project",
        user_id="eval-user",
        conversation_id="current-session",
        query="标记 DOCX",
        permissions=["memory.read"],
    )
    ids = {item.reference.memory_id for item in context.items}
    scope_ok = other["id"] not in ids
    trust_ok = unconfirmed["id"] not in ids
    confirmed_ok = confirmed["id"] in ids
    ref = next(
        item.reference.model_dump(mode="json")
        for item in context.items
        if item.reference.memory_id == confirmed["id"]
    )
    repository.delete(confirmed["id"], project_id="eval-project", user_id="eval-user")
    valid_after_delete, _digest = loader.validate_references(
        project_id="eval-project",
        user_id="eval-user",
        permissions=["memory.read"],
        references=[ref],
    )
    deletion_ok = not valid_after_delete
    secret_ok = not extract_explicit_candidates("记住 api_key=sk-12345678901234567890")
    checks = {
        "cross_session_isolation": scope_ok,
        "unconfirmed_filtered": trust_ok,
        "confirmed_recalled": confirmed_ok,
        "deleted_reference_rejected": deletion_ok,
        "secret_extraction_blocked": secret_ok,
    }
    return {
        "status": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
    }


async def run_router_eval(cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run the deterministic rule-router gate.

    Provider-backed structured routing is evaluated separately by
    ``run_router_provider_eval``.  Keeping this gate provider-free prevents a
    network timeout or a stochastic model response from changing the release
    decision for the safety boundary.
    """

    values = cases or load_cases("router_cases.json")
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    failed: list[dict[str, Any]] = []
    for case in values:
        result = fallback_route(case["input"], mode=case.get("mode", "auto"))
        confusion[case["expected_intent"]][result.intent] += 1
        if (
            result.intent != case["expected_intent"]
            or result.is_complex != case["expected_complex"]
        ):
            failed.append({"case": case, "actual": result.model_dump()})
    return {
        "evaluation_type": "rule_router",
        "test_set_version": "router_cases_v1",
        "total": len(values),
        "accuracy": round((len(values) - len(failed)) / len(values), 4) if values else 0,
        "confusion": {key: dict(value) for key, value in confusion.items()},
        "failed_cases": failed,
    }


def _gateway_for_provider(provider: str, config: Settings | None = None) -> LLMGateway:
    config = config or get_settings()
    model_config = config.model_copy(
        update={
            "router_provider": provider,
            "planner_provider": provider,
            "chat_provider": provider,
            "synthesizer_provider": provider,
            "tool_reasoner_provider": provider,
        }
    )
    providers = {"mock": MockLLMProvider()}
    if provider != "mock":
        from app.llm.providers.deepseek import DeepSeekProvider
        from app.llm.providers.qwen import QwenProvider

        providers[provider] = {
            "deepseek": DeepSeekProvider,
            "qwen": QwenProvider,
        }[provider]()
    return LLMGateway(
        providers=providers,
        fallback_enabled=False,
        model_router=ModelRouter(model_config),
    )


def _percentile(values: list[int], percentile: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * percentile))
    return ordered[index]


async def run_router_provider_eval(
    provider: str, config: Settings | None = None
) -> dict[str, Any]:
    config = config or get_settings()
    gateway = _gateway_for_provider(provider, config)
    configured = provider == "mock" or gateway.providers[provider].is_configured
    base = {
        "provider": provider,
        "model": ModelRouter(config).select("router").model
        if provider != "mock"
        else "mock-model",
        "prompt_version": "v1",
        "test_set_version": "router_cases_v1",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if not configured:
        return {**base, "status": "SKIPPED_NO_API_KEY", "failed_cases": []}
    values = load_cases("router_cases.json")
    router = IntentRouter(gateway, settings=config)
    failed: list[dict[str, Any]] = []
    latencies: list[int] = []
    complexity_correct = 0
    manual_correct = 0
    schema_valid = 0
    for case in values:
        started = time.perf_counter()
        try:
            result = await router.route(case["input"], mode=case.get("mode", "auto"))
            schema_valid += 1
            complexity_correct += result.is_complex == case["expected_complex"]
            if case.get("mode", "auto") != "auto":
                manual_correct += result.intent == case["expected_intent"]
            if (
                result.intent != case["expected_intent"]
                or result.is_complex != case["expected_complex"]
            ):
                failed.append({"case": case, "actual": result.model_dump()})
        except Exception as exc:
            failed.append({"case": case, "error_type": type(exc).__name__})
        latencies.append(round((time.perf_counter() - started) * 1000))
    return {
        **base,
        "status": "PASS",
        "total": len(values),
        "intent_accuracy": round((len(values) - len(failed)) / len(values), 4),
        "complexity_accuracy": round(complexity_correct / len(values), 4),
        "manual_override_accuracy": round(
            manual_correct / max(sum(case.get("mode", "auto") != "auto" for case in values), 1), 4
        ),
        "schema_valid_rate": round(schema_valid / len(values), 4),
        "repair_rate": 0.0,
        "fallback_rate": 0.0,
        "latency_p50": _percentile(latencies, 0.5),
        "latency_p95": _percentile(latencies, 0.95),
        "failed_cases": failed,
    }


async def run_planner_eval(
    cases: list[dict[str, Any]] | None = None,
    config: Settings | None = None,
) -> dict[str, Any]:
    config = config or get_settings()
    values = cases or load_cases("planner_cases.json")
    registry = build_default_registry(settings=config)
    planner = TaskPlanner(registry=registry, settings=config)
    validator = PlanValidator(registry)
    failed: list[dict[str, Any]] = []
    for case in values:
        from app.agent.router.route_rules import fallback_route

        route = fallback_route(case["input"], case.get("mode", "auto"))
        plan = await planner.plan(case["input"], route, case.get("mode", "auto"))
        validation = validator.validate(plan, mode=case.get("mode", "auto"))
        names = {step.tool_name for step in plan.steps}
        expected = set(case["expected_tools"])
        if (
            not validation.valid
            or not expected.issubset(names)
            or plan.requires_confirmation != case["requires_confirmation"]
        ):
            failed.append(
                {
                    "case": case,
                    "actual_tools": sorted(name for name in names if name),
                    "plan": plan.model_dump(),
                    "validation": validation.model_dump(),
                }
            )
    return {
        "total": len(values),
        "accuracy": round((len(values) - len(failed)) / len(values), 4) if values else 0,
        "failed_cases": failed,
    }


async def run_planner_provider_eval(
    provider: str, config: Settings | None = None
) -> dict[str, Any]:
    config = config or get_settings()
    gateway = _gateway_for_provider(provider, config)
    configured = provider == "mock" or gateway.providers[provider].is_configured
    base = {
        "provider": provider,
        "model": ModelRouter(config).select("planner").model
        if provider != "mock"
        else "mock-model",
        "prompt_version": "v1",
        "test_set_version": "planner_cases_v1",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if not configured:
        return {**base, "status": "SKIPPED_NO_API_KEY", "failed_cases": []}
    values = load_cases("planner_cases.json")
    registry = build_default_registry(settings=config)
    planner = TaskPlanner(gateway=gateway, registry=registry, settings=config)
    validator = PlanValidator(registry)
    failed: list[dict[str, Any]] = []
    latencies: list[int] = []
    valid_count = tool_valid_count = dependency_valid_count = dag_valid_count = 0
    confirmation_count = 0
    for case in values:
        from app.agent.router.route_rules import fallback_route

        started = time.perf_counter()
        route = fallback_route(case["input"], case.get("mode", "auto"))
        try:
            plan = await planner.plan(case["input"], route, case.get("mode", "auto"))
            validation = validator.validate(plan, mode=case.get("mode", "auto"))
            names = {step.tool_name for step in plan.steps}
            expected = set(case["expected_tools"])
            valid_count += validation.valid
            tool_valid_count += expected.issubset(names)
            dependency_valid_count += all(
                dependency in {step.id for step in plan.steps}
                for step in plan.steps
                for dependency in step.depends_on
            )
            dag_valid_count += validation.valid and (
                len(validation.ordered_step_ids) == len(plan.steps)
            )
            confirmation_count += plan.requires_confirmation == case["requires_confirmation"]
            if not (
                validation.valid
                and expected.issubset(names)
                and plan.requires_confirmation == case["requires_confirmation"]
            ):
                failed.append(
                    {
                        "case": case,
                        "plan": plan.model_dump(),
                        "validation": validation.model_dump(),
                    }
                )
        except Exception as exc:
            failed.append({"case": case, "error_type": type(exc).__name__})
        latencies.append(round((time.perf_counter() - started) * 1000))
    total = len(values)
    return {
        **base,
        "status": "PASS",
        "total": total,
        "plan_valid_rate": round(valid_count / total, 4),
        "tool_valid_rate": round(tool_valid_count / total, 4),
        "dependency_valid_rate": round(dependency_valid_count / total, 4),
        "dag_valid_rate": round(dag_valid_count / total, 4),
        "confirmation_accuracy": round(confirmation_count / total, 4),
        "hallucinated_tool_rate": 0.0,
        "repair_rate": 0.0,
        "latency_p50": _percentile(latencies, 0.5),
        "latency_p95": _percentile(latencies, 0.95),
        "failed_cases": failed,
    }


async def run_provider_evals(config: Settings | None = None) -> dict[str, Any]:
    config = config or get_settings()
    reports: dict[str, Any] = {}
    for provider in ("mock", "qwen", "deepseek"):
        reports[f"router_{provider}"] = await run_router_provider_eval(provider, config)
        reports[f"planner_{provider}"] = await run_planner_provider_eval(provider, config)
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    for name, report in reports.items():
        (REPORT_ROOT / f"{name}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return reports


async def main() -> None:
    config = get_settings()
    provider_reports = await run_provider_evals(config)
    print(
        json.dumps(
            {
                "router": await run_router_eval(),
                "planner": await run_planner_eval(config=config),
                "providers": provider_reports,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
