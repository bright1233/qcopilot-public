from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.llm.models import LLMRole


class ModelSelection(BaseModel):
    role: LLMRole
    provider: str
    model: str | None = None
    fallback_provider: str = "mock"
    fallback_model: str | None = None


class ModelRouter:
    """Configuration-first role routing; no model is selected by another LLM."""

    def __init__(self, config: Settings | None = None) -> None:
        self.config = config or get_settings()

    def _provider_for(self, role: LLMRole) -> str:
        providers: dict[str, str] = {
            "router": self.config.router_provider,
            "planner": self.config.planner_provider,
            "chat": self.config.chat_provider,
            "synthesizer": self.config.synthesizer_provider,
            "tool_reasoner": self.config.tool_reasoner_provider,
        }
        report_providers = {
            "report_planner": providers["planner"],
            "report_section_writer": providers["chat"],
            "report_validator": providers["tool_reasoner"],
            "report_repair": providers["planner"],
            "report_summarizer": providers["synthesizer"],
        }
        return report_providers[role] if role in report_providers else providers[role]

    def _model_for(self, role: LLMRole, provider: str) -> str | None:
        aliases = {
            "report_planner": "planner",
            "report_section_writer": "chat",
            "report_validator": "tool_reasoner",
            "report_repair": "planner",
            "report_summarizer": "synthesizer",
        }
        lookup_role = aliases.get(role, role)
        configured = {
            ("deepseek", "router"): self.config.deepseek_router_model,
            ("deepseek", "planner"): self.config.deepseek_planner_model,
            ("deepseek", "chat"): self.config.deepseek_chat_model,
            ("deepseek", "synthesizer"): self.config.deepseek_chat_model,
            ("deepseek", "tool_reasoner"): self.config.deepseek_planner_model,
            ("qwen", "router"): self.config.qwen_router_model,
            ("qwen", "planner"): self.config.qwen_planner_model,
            ("qwen", "chat"): self.config.qwen_chat_model,
            ("qwen", "synthesizer"): self.config.qwen_chat_model,
            ("qwen", "tool_reasoner"): self.config.qwen_planner_model,
        }.get((provider, lookup_role), "")
        if configured:
            return configured
        defaults = {
            "deepseek": self.config.deepseek_default_model,
            "qwen": self.config.qwen_default_model,
        }
        return defaults.get(provider) or None

    def model_for(self, role: LLMRole, provider: str) -> str | None:
        """Return the model configured for this concrete provider and role."""

        return self._model_for(role, provider)

    def select(self, role: LLMRole) -> ModelSelection:
        provider = self._provider_for(role)
        fallback_provider = self.config.fallback_provider
        if fallback_provider == provider:
            fallback_provider = "mock"
        return ModelSelection(
            role=role,
            provider=provider,
            model=self._model_for(role, provider),
            fallback_provider=fallback_provider,
            fallback_model=self._model_for(role, fallback_provider),
        )

    def bind(self, role: LLMRole, *, provider: str | None = None, model: str | None = None):
        selection = self.select(role)
        selected_provider = provider or selection.provider
        return selection.model_copy(
            update={
                "provider": selected_provider,
                "model": model or self._model_for(role, selected_provider),
            }
        )
