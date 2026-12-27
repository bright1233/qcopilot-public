"""Real-model conversation title generation."""

import re

from app.agent.harness import StructuredLLMHarness, canonical_digest
from app.core.config import Settings, get_settings
from app.llm.gateway import LLMGateway
from app.llm.models import LLMMessage, LLMRequest


def _fallback_title(user_message: str) -> str:
    value = re.sub(r"\s+", " ", user_message).strip()
    value = value.strip("\"'“”‘’`。！？!? ")
    return value[:24] or "新对话"


def normalize_title(value: str | None, user_message: str) -> str:
    """Normalize a model title while retaining a deterministic safe fallback."""

    candidate = re.sub(r"\s+", " ", (value or "")).strip()
    candidate = candidate.strip("\"'“”‘’`。！？!? ")
    if not candidate or candidate in {"新对话", "对话标题", "用户问题摘要"}:
        return _fallback_title(user_message)
    return candidate[:24]


class ConversationTitleGenerator:
    def __init__(self, gateway: LLMGateway, settings: Settings | None = None) -> None:
        self.gateway = gateway
        self.settings = settings or get_settings()

    async def generate(self, user_message: str, answer: str, project_name: str = "") -> str:
        request = LLMRequest(
            role="chat",
            provider=self.settings.chat_provider,
            messages=[
                LLMMessage(
                    role="system",
                    content=(
                        "你负责给地理信息系统智能助手生成对话标题。只返回一个标题，不要解释。"
                        "标题使用中文，8到20个字，准确概括用户任务对象和动作，不要使用引号、句号或换行。"
                    ),
                ),
                LLMMessage(
                    role="user",
                    content=(
                        f"项目：{project_name or '当前项目'}\n"
                        f"用户问题：{user_message[:600]}\n"
                        f"回答摘要：{answer[:600]}\n"
                        "请生成对话标题。"
                    ),
                ),
            ],
            max_tokens=32,
            temperature=0.1,
            metadata={"purpose": "conversation_title", "allow_mock_fallback": False},
        )
        model_harness = StructuredLLMHarness(
            gateway=self.gateway,
            agent_id="conversation_title",
            operation_id=canonical_digest(
                {
                    "user_message": user_message[:600],
                    "answer": answer[:600],
                    "project_name": project_name,
                }
            ),
            project_id="conversation",
            llm_role="chat",
            max_llm_calls=1,
            max_duration_seconds=30,
            max_input_tokens=4_000,
            max_output_tokens=128,
        )
        response = await model_harness.chat(request)
        return normalize_title(response.content, user_message)
