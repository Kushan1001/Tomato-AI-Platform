import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.gateway.auth import verify_api_key
from app.models.team import Team
from app.models.api_key import APIKey
from app.models.trace import Trace
from app.core.blocked_topics import MASTER_BLOCKED_TOPICS
from app.gateway.router import MODEL_CATALOGUE, ROUTING_POLICIES, get_routing_policy
from app.services.budget_service import get_monthly_usage
from app.services.starter_dataset import add_starter_dataset
from app.services.shadow_service import find_model
from app.services.api_key_service import create_api_key


router = APIRouter(tags=["Admin"])


class CreateTeamRequest(BaseModel):
    team_name: str = Field(min_length=1)
    key_name: str = Field(default="default", min_length=1)
    rpm_limit: int = Field(default=60, gt=0)
    monthly_token_budget: int = Field(default=100000, gt=0)
    monthly_budget_inr: float = Field(default=1000, gt=0)


class UpdateTeamRequest(BaseModel):
    """Only the fields that are sent are changed."""

    team_name: str = Field(default=None, min_length=1, max_length=200)
    rpm_limit: int = Field(default=None, gt=0, le=1_000_000)
    monthly_token_budget: int = Field(default=None, gt=0, le=2_000_000_000)
    monthly_budget_inr: float = Field(default=None, gt=0, le=2_000_000_000)
    routing_policy: Literal["cheapest", "fastest", "best_quality"] = None
    blocked_categories: list[str] = None
    shadow_model: str | None = None
    shadow_percent: int = Field(default=None, ge=0, le=100)


def team_dict(db: Session, team: Team) -> dict:
    usage = get_monthly_usage(db, team.team_id)
    return {
        "team_id": team.team_id,
        "team_name": team.team_name,
        "rpm_limit": team.rpm_limit,
        "monthly_token_budget": team.monthly_token_budget,
        "monthly_budget_inr": float(team.monthly_budget_inr),
        "used_tokens": usage["total_tokens"],
        "used_inr": float(usage["total_cost_inr"]),
        "routing_policy": get_routing_policy(team.team_id, team.routing_policy),
        "blocked_categories": (
            list(MASTER_BLOCKED_TOPICS)
            if team.blocked_categories is None else team.blocked_categories
        ),
        "shadow_model": team.shadow_model,
        "shadow_percent": team.shadow_percent,
    }


class CreateKeyRequest(BaseModel):
    key_name: str = Field(min_length=1, max_length=200)


def verify_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")
):
    admin_key = os.getenv("TOMATO_ADMIN_KEY")

    if not admin_key:
        raise HTTPException(
            status_code=500,
            detail="TOMATO_ADMIN_KEY is not configured on the server"
        )

    if not x_admin_key or not secrets.compare_digest(x_admin_key, admin_key):
        raise HTTPException(
            status_code=401,
            detail="Invalid admin key"
        )

    return True


@router.post("/api/admin/teams")
def create_team(
    request: CreateTeamRequest,
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    team_id = f"team_{secrets.token_hex(6)}"

    team = Team(
        team_id=team_id,
        team_name=request.team_name,
        rpm_limit=request.rpm_limit,
        monthly_token_budget=request.monthly_token_budget,
        monthly_budget_inr=request.monthly_budget_inr,
    )

    db.add(team)
    db.flush()

    raw_api_key, _record = create_api_key(
        db=db,
        team_id=team_id,
        name=request.key_name,
    )

    add_starter_dataset(db, team_id)

    db.commit()

    return {
        **team_dict(db, team),
        "message": "Team and API key created successfully",
        "api_key": raw_api_key,
    }


@router.get("/api/admin/teams")
def list_teams(
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    teams = db.query(Team).order_by(Team.id).all()

    return [team_dict(db, team) for team in teams]


@router.get("/api/admin/policies")
def list_policies(_: bool = Depends(verify_admin_key)):
    """The choices available when editing a team."""

    return {
        "routing_policies": ROUTING_POLICIES,
        "blocked_categories": list(MASTER_BLOCKED_TOPICS),
        "models": [f"{m.provider}:{m.model}" for m in MODEL_CATALOGUE if m.enabled],
    }


@router.patch("/api/admin/teams/{team_id}")
def update_team(
    team_id: str,
    request: UpdateTeamRequest,
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    team = db.query(Team).filter(Team.team_id == team_id).first()

    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    changes = request.model_dump(exclude_unset=True)

    # Built-in categories or the team's own words.
    if any(not 3 <= len(topic.strip()) <= 100 for topic in changes.get("blocked_categories") or []):
        raise HTTPException(status_code=400, detail="Each blocked topic needs 3 to 100 characters")

    if changes.get("shadow_model") and find_model(changes["shadow_model"]) is None:
        raise HTTPException(status_code=400, detail="Unknown shadow model")

    for field, value in changes.items():
        setattr(team, field, value)
    db.commit()

    return team_dict(db, team)


def verify_spend_viewer(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Admins, or any signed-in team on a demo deployment."""
    if settings.ENABLE_EVAL_HOOKS and authorization and not x_admin_key:
        return verify_api_key(authorization, db)
    return verify_admin_key(x_admin_key)


@router.get("/api/admin/spend-by-team")
def spend_by_team(
    hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
    _=Depends(verify_spend_viewer),
):
    """Every team's gateway usage in the period, highest spend first."""

    start_time = datetime.now(timezone.utc) - timedelta(hours=hours)
    spend = func.coalesce(func.sum(Trace.cost_inr), 0)

    rows = (
        db.query(
            Team.team_id,
            Team.team_name,
            func.count(Trace.id),
            func.coalesce(func.sum(case((Trace.status_code >= 400, 1), else_=0)), 0),
            spend,
            func.percentile_cont(0.50).within_group(Trace.latency_ms),
            func.percentile_cont(0.95).within_group(Trace.latency_ms),
        )
        .outerjoin(
            Trace,
            and_(Trace.team_id == Team.team_id, Trace.created_at >= start_time),
        )
        .group_by(Team.team_id, Team.team_name)
        .order_by(spend.desc(), Team.team_name)
        .all()
    )

    return {
        "period_hours": hours,
        "teams": [
            {
                "team_id": team_id,
                "team_name": team_name,
                "requests": requests,
                "error_rate_percent": round(errors / requests * 100, 2) if requests else 0,
                "spend_inr": round(float(total), 6),
                "p50_latency_ms": p50,
                "p95_latency_ms": p95,
            }
            for team_id, team_name, requests, errors, total, p50, p95 in rows
        ],
    }


@router.get("/api/admin/teams/{team_id}/keys")
def list_team_keys(
    team_id: str,
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    team = db.query(Team).filter(Team.team_id == team_id).first()

    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    keys = db.query(APIKey).filter(APIKey.team_id == team_id).all()

    return [
        {
            "id": key.id,
            "key_name": key.name,
            "is_active": key.is_active,
        }
        for key in keys
    ]


@router.post("/api/admin/teams/{team_id}/keys")
def create_team_key(
    team_id: str,
    request: CreateKeyRequest,
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    team = db.query(Team).filter(Team.team_id == team_id).first()

    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    raw_api_key, record = create_api_key(
        db=db,
        team_id=team_id,
        name=request.key_name,
    )
    db.commit()

    return {
        "message": "API key created successfully",
        "id": record.id,
        "team_id": team_id,
        "key_name": record.name,
        "is_active": record.is_active,
        "api_key": raw_api_key,
    }


@router.post("/api/admin/keys/{api_key_id}/revoke")
def revoke_api_key(
    api_key_id: int,
    db: Session = Depends(get_db),
    _: bool = Depends(verify_admin_key),
):
    key = db.query(APIKey).filter(APIKey.id == api_key_id).first()

    if not key:
        raise HTTPException(status_code=404, detail="API key not found")

    key.is_active = False
    db.commit()

    return {
        "message": "API key revoked successfully",
        "api_key_id": api_key_id,
    }
