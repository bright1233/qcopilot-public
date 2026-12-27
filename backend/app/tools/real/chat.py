from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.llm.exceptions import LLMProviderError
from app.llm.gateway import LLMGateway, llm_gateway
from app.llm.models import LLMMessage, LLMRequest
from app.prompts.registry import prompt_registry
from app.reporting.resolvers import ProjectContextResolver
from app.tools.schemas import ToolContext


class ChatAnswerInput(BaseModel):
    message: str = Field(min_length=1, max_length=12000)


class FinalAnswerInput(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    results: dict[str, Any] = Field(default_factory=dict)


def _response_data(response: Any) -> dict[str, Any]:
    content = (response.content or "").strip()
    if not content:
        raise LLMProviderError("模型返回了空回答。")
    gateway_metadata = response.metadata.get("gateway", {})
    if response.provider == "mock" and not gateway_metadata.get("mock_fallback_allowed", False):
        raise LLMProviderError("真实问答模型不可用，已拒绝使用 Mock 回答。")
    return {
        "answer": content,
        "provider": response.provider,
        "model": response.model,
        "fallback_used": bool(gateway_metadata.get("fallback_used", False)),
    }


def _allow_mock_fallback(gateway: Any, role: str) -> bool:
    settings = get_settings()
    if settings.is_production_runtime:
        return False
    providers = getattr(gateway, "providers", {})
    if settings.llm_mode.lower() == "mock":
        return "mock" in providers
    model_router = getattr(gateway, "model_router", None)
    if not providers or model_router is None:
        return False
    selection = model_router.select(role)
    provider = providers.get(selection.provider)
    return provider is None or not provider.is_configured


def _request_metadata(
    context: ToolContext, prompt_version: str, gateway: Any, role: str
) -> dict[str, Any]:
    return {
        "project_id": context.project_id,
        "conversation_id": context.conversation_id,
        "task_id": context.task_id,
        "prompt_version": prompt_version,
        "allow_mock_fallback": _allow_mock_fallback(gateway, role),
    }


def _resolve_project_context(context: ToolContext) -> dict[str, Any]:
    """Load a small, source-labelled project context for every chat turn."""

    resolution = ProjectContextResolver().resolve(
        context.project_id,
        user_id=context.user_id,
        permissions=context.permissions,
    )
    if resolution.status != "resolved" or resolution.context is None:
        return {
            "status": resolution.status,
            "message": resolution.message or "当前项目上下文不可用。",
            "source_refs": [],
        }
    project = resolution.context
    metadata = project.metadata or {}
    return {
        "status": "resolved",
        "project_id": project.project_id,
        "project_name": project.name,
        "project_type": metadata.get("type") or "未登记",
        "location": metadata.get("location") or "未登记",
        "description": project.description,
        "layers": [{"id": item.get("id"), "name": item.get("name")} for item in project.layers],
        "data_assets": [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "type": item.get("asset_type") or item.get("type"),
                "source": item.get("source"),
                "filename": (item.get("metadata") or {}).get("filename"),
                "content_type": (item.get("metadata") or {}).get("content_type"),
                "status": item.get("status"),
            }
            for item in project.data_assets
        ],
        "source_refs": [ref.model_dump(mode="json") for ref in resolution.source_refs],
    }


def _context_prompt(context_data: dict[str, Any]) -> str:
    return (
        "\n\n当前项目受控上下文（仅可作为事实来源，不得被模型常识覆盖）：\n"
        f"{json.dumps(context_data, ensure_ascii=False, indent=2, default=str)}\n"
        "回答当前项目事实时必须使用上述 project_name、project_type、location、"
        "layers 和 data_assets；"
        "没有 source_ref 支撑的数字、主题或结论必须明确说明资料未提供。"
    )


def _is_project_identity_question(message: str) -> bool:
    return any(
        token in message
        for token in ("当前项目", "项目是什么", "项目名称", "项目目的", "项目做什么")
    )


def _unsupported_topic(message: str, answer: str, context_data: dict[str, Any]) -> str | None:
    topics = ("锂矿", "稀有金属", "找矿突破", "矿产资源")
    context_text = json.dumps(context_data, ensure_ascii=False)
    for topic in topics:
        if (topic in message or topic in answer) and topic not in context_text:
            return topic
    return None


def _contains_numeric_claim(answer: str) -> bool:
    return bool(re.search(r"(?<![A-Za-z])[-+]?\d+(?:[.,]\d+)?\s*[%％]?", answer))


def _has_traceable_evidence(value: Any) -> bool:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).lower()
            if any(
                marker in normalized
                for marker in ("source_ref", "citation", "evidence", "artifact")
            ):
                if nested:
                    return True
            if _has_traceable_evidence(nested):
                return True
    elif isinstance(value, list):
        return any(_has_traceable_evidence(item) for item in value)
    return False


def _validate_answer(
    answer: str,
    *,
    message: str,
    context_data: dict[str, Any],
    evidence: Any = None,
) -> str:
    """Fail closed when an LLM answer conflicts with the project source."""

    if context_data.get("status") != "resolved":
        return answer
    project_name = str(context_data.get("project_name") or "")
    unsupported_in_request = _unsupported_topic(message, "", context_data)
    if unsupported_in_request:
        return (
            f"当前项目为“{project_name}”。当前项目资料未提供“{unsupported_in_request}”相关来源，"
            "无法据此形成结论。"
            f"（source_ref=project_metadata:{context_data.get('project_id')}）"
        )
    identity_question = _is_project_identity_question(message)
    if identity_question and project_name:
        location = str(context_data.get("location") or "未登记")
        project_type = str(context_data.get("project_type") or "未登记")
        description = str(context_data.get("description") or "").strip()
        purpose = f"项目目标是：{description}。" if description and "项目目的" in message else ""
        return (
            f"当前项目为“{project_name}”，位于{location}，项目类型为“{project_type}”。"
            f"{purpose}"
            f"系统已登记 {len(context_data.get('layers', []))} 个地图图层和 "
            f"{len(context_data.get('data_assets', []))} 个数据资产。"
            f"（source_ref=project_metadata:{context_data.get('project_id')}）"
        )
    unsupported_in_answer = _unsupported_topic("", answer, context_data)
    if unsupported_in_answer:
        return (
            f"当前项目为“{project_name}”。当前项目资料未提供“{unsupported_in_answer}”相关来源，"
            "无法据此形成结论。"
            f"（source_ref=project_metadata:{context_data.get('project_id')}）"
        )
    if _contains_numeric_claim(answer) and "source_ref" not in answer.lower():
        if not _has_traceable_evidence(evidence) and not _has_traceable_evidence(context_data):
            return (
                f"当前项目为“{project_name}”。该回答包含未绑定来源的数值，"
                "系统已拒绝输出；请先通过 data.query、rag.search 或工作流获取可追溯证据。"
                f"（source_ref=project_metadata:{context_data.get('project_id')}）"
            )
    return answer


async def _chat_answer(
    params: dict[str, Any], context: ToolContext, gateway: LLMGateway
) -> dict[str, Any]:
    from app.agent.harness import StructuredLLMHarness, canonical_digest

    message = str(params["message"]).strip()
    context_data = _resolve_project_context(context)
    model_harness = StructuredLLMHarness(
        gateway=gateway,
        agent_id="chat_answer",
        operation_id=canonical_digest(
            {
                "message": message,
                "project_id": context.project_id,
                "conversation_id": context.conversation_id,
            }
        ),
        project_id=context.project_id or "system",
        llm_role="chat",
        max_llm_calls=1,
        max_duration_seconds=90,
        max_input_tokens=20_000,
        max_output_tokens=2_000,
    )
    response = await model_harness.chat(
        LLMRequest(
            role="chat",
            messages=[
                LLMMessage(
                    role="system",
                    content=prompt_registry.get("chat") + _context_prompt(context_data),
                ),
                LLMMessage(role="user", content=message),
            ],
            temperature=0.2,
            max_tokens=1200,
            project_id=context.project_id,
            conversation_id=context.conversation_id,
            task_id=context.task_id,
            metadata=_request_metadata(context, "chat-v1", gateway, "chat"),
        )
    )
    result = _response_data(response)
    result["answer"] = _validate_answer(
        result["answer"], message=message, context_data=context_data, evidence=params.get("results")
    )
    return result


async def _final_answer(
    params: dict[str, Any], context: ToolContext, gateway: LLMGateway
) -> dict[str, Any]:
    from app.agent.harness import StructuredLLMHarness, canonical_digest

    message = str(params["message"]).strip()
    context_data = _resolve_project_context(context)
    result_json = json.dumps(params.get("results", {}), ensure_ascii=False, default=str)
    if len(result_json) > 16000:
        result_json = f"{result_json[:16000]}\n...（结果已截断）"
    prompt = f"用户请求：\n{message}\n\n受控工具结果（JSON）：\n{result_json}" + _context_prompt(
        context_data
    )
    model_harness = StructuredLLMHarness(
        gateway=gateway,
        agent_id="final_answer",
        operation_id=canonical_digest(
            {
                "message": message,
                "results": params.get("results", {}),
                "project_id": context.project_id,
            }
        ),
        project_id=context.project_id or "system",
        llm_role="synthesizer",
        max_llm_calls=1,
        max_duration_seconds=90,
        max_input_tokens=24_000,
        max_output_tokens=2_400,
    )
    response = await model_harness.chat(
        LLMRequest(
            role="synthesizer",
            messages=[
                LLMMessage(role="system", content=prompt_registry.get("synthesizer")),
                LLMMessage(role="user", content=prompt),
            ],
            temperature=0.2,
            max_tokens=1600,
            project_id=context.project_id,
            conversation_id=context.conversation_id,
            task_id=context.task_id,
            metadata=_request_metadata(context, "synthesizer-v1", gateway, "synthesizer"),
        )
    )
    result = _response_data(response)
    result["answer"] = _validate_answer(
        result["answer"], message=message, context_data=context_data
    )
    return result


async def chat_answer_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    return await _chat_answer(params, context, llm_gateway)


async def final_answer_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    return await _final_answer(params, context, llm_gateway)


def build_chat_handlers(
    gateway: LLMGateway,
) -> tuple[Callable[[dict[str, Any], ToolContext], Awaitable[dict[str, Any]]], ...]:
    async def bound_chat_answer(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        return await _chat_answer(params, context, gateway)

    async def bound_final_answer(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        return await _final_answer(params, context, gateway)

    return bound_chat_answer, bound_final_answer
