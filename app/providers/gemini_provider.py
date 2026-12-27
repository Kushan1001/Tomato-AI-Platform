from app.core.config import settings
from app.providers.openai_compatible import OpenAICompatibleProvider


class GeminiProvider(OpenAICompatibleProvider):

    name = "gemini"

    def __init__(self):
        super().__init__(
            api_key=settings.GEMINI_API_KEY,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
        )

    async def chat(self, messages, model, params=None, **options):
        # Parameters that Gemini's OpenAI-compatible API does not accept.
        params = {k: v for k, v in (params or {}).items() if k not in ("seed", "user", "presence_penalty", "frequency_penalty")}
        return await super().chat(messages, model, params=params, **options)
