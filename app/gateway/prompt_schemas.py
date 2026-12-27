from pydantic import BaseModel, Field
from typing import Any


class PromptCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class PromptVersionCreate(BaseModel):
    template: str = Field(min_length=1)
    variables: list[str] = Field(default_factory=list)


# Render a prompt with variables
class PromptRenderRequest(BaseModel):
    values: dict[str, Any]


class EvalDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class EvalCaseCreate(BaseModel):
    input_data: dict[str, Any]
    expected_output: dict[str, Any]


class EvalCasesCreate(BaseModel):
    cases: list[EvalCaseCreate]


class EvalRunCreate(BaseModel):
    prompt_version_id: int
    dataset_id: int
    model: str


class EvalComparisonRequest(BaseModel):
    prompt_version_ids: list[int] = Field(min_length=2)
    dataset_id: int
    models: list[str] = Field(min_length=2)