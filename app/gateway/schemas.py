from pydantic import BaseModel, Field
from typing import Literal, Any


class ToolFunction(BaseModel):
    name : str
    description : str | None = None
    parameters : dict[str, Any] = Field(default_factory = dict)


class Tool(BaseModel):
    type: Literal['function'] = 'function'
    function: ToolFunction


class Message(BaseModel):
    role : Literal['user', 'system', 'assistant']
    content: str | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None



class ChatRequest(BaseModel):
    model: str
    messages: list[Message]
    stream: bool = False
    tools: list[Tool] | None = None
    tool_choice: str | dict[str, Any] | None = None

    response_format: dict[str, Any] | None = None
