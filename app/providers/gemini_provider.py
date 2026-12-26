from app.core.config import settings
from app.providers.base import BaseProvider
from openai import AsyncOpenAI

class GeminiProvider(BaseProvider):

    def __init__(self):
        self.client = AsyncOpenAI(api_key= settings.GEMINI_API_KEY,
                                  base_url=('https://generativelanguage.googleapis.com/v1beta/openai/')
                                )

    async def chat(self, messages, model):
        response = await self.client.chat.completions.create(
            messages = messages,
            model = model
        )

        return response
        
