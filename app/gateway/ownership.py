"""Route guards: a team can only reach its own prompts, datasets and runs.

Another team's record gives the same 404 as a missing one, so IDs reveal nothing.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.gateway.auth import verify_api_key
from app.models.eval_dataset import EvalDataset
from app.models.eval_run import EvalRun
from app.models.prompt import Prompt
from app.models.prompt_version import PromptVersion


def _require(found, name: str):
    if not found:
        raise HTTPException(status_code=404, detail=f"{name} not found")


def _owns_dataset(db: Session, team_id: str, dataset_id: int) -> bool:
    return (
        db.query(EvalDataset.id)
        .filter(EvalDataset.id == dataset_id, EvalDataset.team_id == team_id)
        .first()
    ) is not None


def owned_prompt(
    prompt_id: int,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    _require(
        db.query(Prompt.id)
        .filter(Prompt.id == prompt_id, Prompt.team_id == auth_context["team_id"])
        .first(),
        "Prompt",
    )


def owned_dataset(
    dataset_id: int,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    _require(_owns_dataset(db, auth_context["team_id"], dataset_id), "Evaluation dataset")


def owned_run(
    run_id: int,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    _require(
        db.query(EvalRun.id)
        .join(PromptVersion, PromptVersion.id == EvalRun.prompt_version_id)
        .join(Prompt, Prompt.id == PromptVersion.prompt_id)
        .filter(EvalRun.id == run_id, Prompt.team_id == auth_context["team_id"])
        .first(),
        "Evaluation run",
    )


def require_eval_inputs(db: Session, team_id: str, version_ids: list[int], dataset_id: int):
    """Check the prompt versions and dataset named in a request body."""
    owned = (
        db.query(PromptVersion.id)
        .join(Prompt, Prompt.id == PromptVersion.prompt_id)
        .filter(PromptVersion.id.in_(version_ids), Prompt.team_id == team_id)
        .count()
    )
    _require(owned == len(set(version_ids)), "Prompt version")
    _require(_owns_dataset(db, team_id, dataset_id), "Evaluation dataset")
