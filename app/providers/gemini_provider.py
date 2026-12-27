
from app.core.config import settings
from app.providers.base import BaseProvider
from openai import AsyncOpenAI


class GeminiProvider(BaseProvider):

    def __init__(self):
        self.client = AsyncOpenAI(
            api_key=settings.GEMINI_API_KEY,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
        )

    async def chat(
        self,
        messages,
        model,
        stream=False,
        tools=None,
        tool_choice=None
    ):

        request_params = {
            "model": model,
            "messages": messages,
            "stream": stream
        }

        if tools:
            request_params["tools"] = tools

        if tool_choice:
            request_params["tool_choice"] = tool_choice

        # Request token usage in the final streaming chunk
        if stream:
            request_params["stream_options"] = {
                "include_usage": True
            }

        response = await self.client.chat.completions.create(
            **request_params
        )

        return response
