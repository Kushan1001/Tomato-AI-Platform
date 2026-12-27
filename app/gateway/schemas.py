from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


class ToolFunction(BaseModel):
    name: str
    description: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class Tool(BaseModel):
    type: Literal["function"] = "function"
    function: ToolFunction


class Message(BaseModel):
    # The tool role is needed when the agent sends tool results back to /chat.
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


    @field_validator("content", mode="before")
    @classmethod
    def join_text_parts(cls, content):
        """OpenAI clients may send content as a list of text parts."""
        if isinstance(content, list):
            if any(not isinstance(p, dict) or p.get("type") != "text" for p in content):
                raise ValueError("Only text content is supported")
            return "\n".join(p.get("text") or "" for p in content)
        return content


class ChatRequest(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1)
    stream: bool = False
    tools: list[Tool] | None = None
    tool_choice: str | dict[str, Any] | None = None
    response_format: dict[str, Any] | None = None

    # Passed on to the provider unchanged.
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = Field(default=None, gt=0)
    max_completion_tokens: int | None = Field(default=None, gt=0)
    stop: str | list[str] | None = None
    seed: int | None = None
    presence_penalty: float | None = None
    frequency_penalty: float | None = None
    user: str | None = None

    def provider_params(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True, include={
            "temperature", "top_p", "max_tokens", "max_completion_tokens", "stop",
            "seed", "presence_penalty", "frequency_penalty", "user",
        })
