from openai import AsyncOpenAI

from app.providers.base import BaseProvider

# Retries are handled in app/gateway/execution.py, where the circuit breaker sees them.
CLIENT_OPTIONS = {"max_retries": 0, "timeout": 30.0}

# Gemini rejects tool calls made by another provider unless they carry this marker.
FOREIGN_TOOL_CALL = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class OpenAICompatibleProvider(BaseProvider):

    name = None

    def __init__(self, **options):
        self.client = AsyncOpenAI(**CLIENT_OPTIONS, **options)

    def prepare_messages(self, messages):
        """A conversation can move between providers, so fit its tool calls to this one."""

        prepared = []
        for message in messages:
            if message.get("tool_calls"):
                calls = []
                for call in message["tool_calls"]:
                    call = dict(call)
                    signature = call.pop("extra_content", None)
                    if self.name == "gemini":
                        call["extra_content"] = signature or FOREIGN_TOOL_CALL
                    calls.append(call)
                message = {**message, "tool_calls": calls}
            prepared.append(message)
        return prepared

    async def chat(self, messages, model, stream=False, tools=None, tool_choice=None, params=None):

        request = {**(params or {}), "model": model, "messages": self.prepare_messages(messages), "stream": stream}

        if tools:
            request["tools"] = tools
            if tool_choice:
                request["tool_choice"] = tool_choice

        if stream:
            # Reports token usage in the last chunk.
            request["stream_options"] = {"include_usage": True}

        return await self.client.chat.completions.create(**request)
