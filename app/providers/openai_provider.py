from app.core.config import settings
from app.providers.openai_compatible import OpenAICompatibleProvider


class OpenAIProvider(OpenAICompatibleProvider):

    name = "openai"

    def __init__(self):
        super().__init__(api_key=settings.OPENAI_API_KEY)
