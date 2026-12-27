from pydantic import BaseModel, Field


class RefundChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=4000)
    model: str = "auto"


class RefundSettingsUpdate(BaseModel):
    prompt_id: int | None


class RefundChatResponse(BaseModel):
    reply: str
    team_id: str
    tool_calls: int
