from app.core.config import settings
from app.providers.base import BaseProvider
from openai import AsyncOpenAI


class OpenAIProvider(BaseProvider):

    def __init__(self):
        self.client = AsyncOpenAI(api_key = settings.OPENAI_API_KEY)

    async def chat(self, messages, model):
        response = await self.client.chat.completions.create(
            model = model,
            messages = messages
        )

        return response

    
