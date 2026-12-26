from pydantic import BaseModel
from typing import Literal

class Message(BaseModel):
    role : Literal['user', 'system', 'assistant']
    content: str

class ChatRequest(BaseModel):
    model: str
    messages: list[Message]