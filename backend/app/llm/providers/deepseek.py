from app.core.config import Settings, get_settings
from app.llm.providers.http_compatible import OpenAICompatibleProvider


class DeepSeekProvider(OpenAICompatibleProvider):
    name = "deepseek"

    def __init__(self, settings: Settings | None = None) -> None:
        config = settings or get_settings()
        super().__init__(api_key=config.deepseek_api_key, base_url=config.deepseek_base_url)
