"""Shadow traffic: copy a share of live requests to a candidate model.

The copy runs after the user has been answered, so it can never slow down,
change or break a reply. Its cost is real and counts towards the team's budget.
"""

import asyncio
import random
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.gateway.execution import providers
from app.gateway.router import MODEL_CATALOGUE
from app.models.shadow_result import ShadowResult
from app.services.budget_service import release_reservation, reserve_budget, settle_reservation
from app.services.embedding_service import embedding_service
from app.services.pricing_service import calculate_cost
from app.services.semantic_cache import semantic_cache
from app.services.token_service import estimate_input_tokens
from app.services.usage_service import extract_usage, record_usage

MAX_IN_FLIGHT = 10
TIMEOUT_SECONDS = 60

# Keeps references so running tasks are not garbage collected.
_running: set[asyncio.Task] = set()


def find_model(name: str | None):
    """Look up an enabled model by its "provider:model" name."""
    return next(
        (m for m in MODEL_CATALOGUE if m.enabled and f"{m.provider}:{m.model}" == name),
        None,
    )


def should_shadow(shadow_model: str | None, shadow_percent: int) -> bool:
    return bool(shadow_model) and random.random() * 100 < shadow_percent


def start(shadow_model: str, **request):
    """Run a shadow copy in the background, or skip it when too many are running."""
    candidate = find_model(shadow_model)
    if candidate is None or candidate.model == request["primary_model"]:
        return
    if len(_running) >= MAX_IN_FLIGHT:
        return
    task = asyncio.create_task(_run(candidate, **request))
    _running.add(task)
    task.add_done_callback(_running.discard)


def _with_session(work, *args):
    db = SessionLocal()
    try:
        return work(db, *args)
    finally:
        db.close()


async def _similarity(first: str, second: str) -> float | None:
    if not first.strip() or not second.strip():
        return None
    try:
        a, b = await asyncio.gather(
            embedding_service.create_embedding(first),
            embedding_service.create_embedding(second),
        )
        return semantic_cache.cosine_similarity(a, b)
    except Exception as error:
        print("SHADOW SIMILARITY ERROR:", repr(error), flush=True)
        return None


async def _run(candidate, *, request_id, team_id, api_key_id, messages, primary_model,
               primary_answer, primary_latency_ms, primary_output_tokens, primary_cost_inr):
    reservation_id = None
    try:
        tokens = estimate_input_tokens(messages, model=candidate.model)

        def reserve(db):
            reserved_id, _ = reserve_budget(
                db, team_id, tokens + 1000, calculate_cost(candidate.model, tokens, 1000)
            )
            return reserved_id

        reservation_id = await asyncio.to_thread(_with_session, reserve)
        if reservation_id is None:
            return  # Never let shadow traffic push a team over budget.

        result = ShadowResult(
            request_id=request_id,
            team_id=team_id,
            primary_model=primary_model,
            primary_latency_ms=primary_latency_ms,
            primary_output_tokens=primary_output_tokens,
            primary_cost_inr=primary_cost_inr,
            candidate_model=candidate.model,
        )
        usage = {"available": False}
        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                providers[candidate.provider].chat(
                    messages=messages, model=candidate.model, stream=False
                ),
                TIMEOUT_SECONDS,
            )
            result.candidate_latency_ms = (time.perf_counter() - started) * 1000
            answer = response.choices[0].message.content or ""
            usage = extract_usage(response)
            if usage["available"]:
                result.candidate_output_tokens = usage["output_tokens"]
                result.candidate_cost_inr = calculate_cost(
                    candidate.model, usage["input_tokens"], usage["output_tokens"]
                )
            result.similarity = await _similarity(primary_answer, answer)
        except Exception as error:
            result.candidate_latency_ms = (time.perf_counter() - started) * 1000
            result.error = type(error).__name__

        def save(db):
            record_usage(
                db, team_id, api_key_id, candidate.provider, candidate.model,
                usage, result.candidate_cost_inr,
            )
            db.add(result)
            db.commit()
            finish = release_reservation if result.error else settle_reservation
            finish(db, reservation_id)

        await asyncio.to_thread(_with_session, save)
        reservation_id = None

    except Exception as error:
        print("SHADOW ERROR:", repr(error), flush=True)
        if reservation_id is not None:
            await asyncio.to_thread(_with_session, release_reservation, reservation_id)


def report(db: Session, team_id: str, hours: int) -> list[dict]:
    """Compare each live model with its candidate over the same requests."""
    S = ShadowResult
    ok = S.error.is_(None)

    def paired(column):
        # Failed candidate calls are counted separately, not averaged in.
        return case((ok, column))

    def percentile(share, column):
        return func.percentile_cont(share).within_group(paired(column))

    rows = (
        db.query(
            S.primary_model,
            S.candidate_model,
            func.count(S.id),
            func.count(S.error),
            func.avg(S.similarity),
            percentile(0.5, S.primary_latency_ms),
            percentile(0.95, S.primary_latency_ms),
            func.avg(paired(S.primary_cost_inr)),
            func.avg(paired(S.primary_output_tokens)),
            percentile(0.5, S.candidate_latency_ms),
            percentile(0.95, S.candidate_latency_ms),
            func.avg(paired(S.candidate_cost_inr)),
            func.avg(paired(S.candidate_output_tokens)),
        )
        .filter(
            S.team_id == team_id,
            S.created_at >= datetime.now(timezone.utc) - timedelta(hours=hours),
        )
        .group_by(S.primary_model, S.candidate_model)
        .order_by(func.count(S.id).desc())
        .all()
    )

    def side(model, values):
        p50, p95, cost, tokens = (None if v is None else float(v) for v in values)
        return {
            "model": model,
            "p50_latency_ms": p50,
            "p95_latency_ms": p95,
            "average_cost_inr": cost,
            "average_output_tokens": tokens,
        }

    return [
        {
            "requests": row[2],
            "candidate_errors": row[3],
            "average_similarity": None if row[4] is None else float(row[4]),
            "live": side(row[0], row[5:9]),
            "candidate": side(row[1], row[9:13]),
        }
        for row in rows
    ]
