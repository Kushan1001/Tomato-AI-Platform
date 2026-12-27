"""Hooks for the contest's automated tests and the console's demo team button.

Only added when ENABLE_EVAL_HOOKS is on, because anyone can call them.
"""

import secrets

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.gateway.execution import providers
from app.models.team import Team
from app.services.api_key_service import create_api_key
from app.services.starter_dataset import add_starter_dataset

router = APIRouter(prefix="/api/eval")


class EvalTeamRequest(BaseModel):
    rpm: int = Field(default=60, ge=0, le=10_000)
    # Capped, because this endpoint is public and models cost real money.
    budget_inr: float = Field(default=20, ge=0, le=1000)
    blocked_topics: list[str] = Field(default=[], max_length=50)


@router.post("/team")
def create_eval_team(request: EvalTeamRequest | None = None, db: Session = Depends(get_db)):
    request = request or EvalTeamRequest()
    team_id = f"eval_{secrets.token_hex(6)}"

    db.add(Team(
        team_id=team_id,
        team_name=f"Demo {team_id[-4:]}",
        rpm_limit=request.rpm,
        monthly_token_budget=5_000_000,
        monthly_budget_inr=request.budget_inr,
        blocked_categories=[topic.strip() for topic in request.blocked_topics if topic.strip()],
    ))
    db.flush()

    api_key, _ = create_api_key(db=db, team_id=team_id, name="Demo key")
    add_starter_dataset(db, team_id)
    db.commit()

    return {"api_key": api_key}


@router.get("/providers")
def list_providers():
    return {"providers": list(providers)}
