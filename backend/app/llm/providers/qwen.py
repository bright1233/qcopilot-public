from app.core.config import Settings, get_settings
from app.llm.providers.http_compatible import OpenAICompatibleProvider


class QwenProvider(OpenAICompatibleProvider):
    name = "qwen"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        super().__init__(
            api_key=self.settings.qwen_api_key or self.settings.dashscope_api_key,
            base_url=self.settings.qwen_base_url,
        )

    def _headers(self) -> dict[str, str]:
        headers = super()._headers()
        if self.settings.qwen_workspace_id:
            headers["X-DashScope-WorkSpace"] = self.settings.qwen_workspace_id
        return headers
