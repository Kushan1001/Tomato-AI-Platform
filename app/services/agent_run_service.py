import uuid

from sqlalchemy.orm import Session

from app.models.agent_run import AgentRun
from app.models.order import Order, Refund
from app.models.trace import Trace
from app.services.pii_service import pii_service
from app.services.refund_order_service import check_refund_eligibility

# Dates are left readable; they are order facts, not customer identity.
PII_ENTITIES = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IN_PASSPORT", "IN_IFSC"]


def _redact(text):
    return pii_service.redact_text(text, entities=PII_ENTITIES) if text else text


def _safe_step(step: dict) -> dict:
    """Remove customer details from a tool step before it is stored."""
    if step["type"] != "tool":
        return step
    step = {**step, "arguments": dict(step["arguments"]), "result": dict(step["result"])}
    for part in ("arguments", "result"):
        if isinstance(step[part].get("reason"), str):
            step[part]["reason"] = _redact(step[part]["reason"])
    if isinstance(step["result"].get("order"), dict):
        step["result"]["order"] = {**step["result"]["order"], "customer_name": "[PERSON]"}
    return step


def save_run(db: Session, team_id: str, message: str, steps: list, latency_ms: float,
             reply: str | None = None, error: str | None = None) -> str | None:
    """Store a run. A tracing failure must never break the customer's reply."""
    try:
        db.rollback()
        run = AgentRun(
            run_id=f"run_{uuid.uuid4().hex}",
            team_id=team_id,
            message=_redact(message),
            reply=_redact(reply),
            status="failed" if error else "completed",
            error=error,
            latency_ms=latency_ms,
            steps=[_safe_step(step) for step in steps],
        )
        db.add(run)
        db.commit()
        return run.run_id
    except Exception as save_error:
        db.rollback()
        print("AGENT RUN SAVE ERROR:", repr(save_error), flush=True)
        return None


def _summary(run: AgentRun) -> dict:
    return {
        "run_id": run.run_id,
        "message": run.message,
        "status": run.status,
        "latency_ms": run.latency_ms,
        "model_calls": sum(step["type"] == "model" for step in run.steps),
        "tools": [step["name"] for step in run.steps if step["type"] == "tool"],
        "created_at": run.created_at,
    }


def list_runs(db: Session, team_id: str, limit: int) -> list[dict]:
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.team_id == team_id)
        .order_by(AgentRun.id.desc())
        .limit(limit)
        .all()
    )
    return [_summary(run) for run in runs]


def get_run(db: Session, team_id: str, run_id: str) -> dict | None:
    run = (
        db.query(AgentRun)
        .filter(AgentRun.run_id == run_id, AgentRun.team_id == team_id)
        .first()
    )
    if not run:
        return None

    request_ids = [step["request_id"] for step in run.steps if step.get("request_id")]
    traces = {
        trace.request_id: trace
        for trace in db.query(Trace).filter(
            Trace.request_id.in_(request_ids), Trace.team_id == team_id
        )
    }

    steps = []
    for step in run.steps:
        if step["type"] == "model":
            trace = traces.get(step.get("request_id"))
            # None until the trace worker has written it.
            step = {**step, "gateway_trace": trace and {
                "provider": trace.provider,
                "model": trace.model,
                "input_tokens": trace.input_tokens,
                "output_tokens": trace.output_tokens,
                "cost_inr": float(trace.cost_inr or 0),
                "latency_ms": trace.latency_ms,
                "fallback_used": trace.fallback_used,
                "status_code": trace.status_code,
            }}
        steps.append(step)

    return {**_summary(run), "reply": run.reply, "error": run.error, "steps": steps}


def list_orders(db: Session) -> list[dict]:
    result = []
    for order in db.query(Order).order_by(Order.id).all():
        eligibility = check_refund_eligibility(db, order.order_id)
        refund = (
            db.query(Refund)
            .filter(Refund.order_id == order.order_id)
            .order_by(Refund.created_at.desc())
            .first()
        )
        result.append({
            "order_id": order.order_id,
            "product_name": order.product_name,
            "amount": float(order.amount),
            "status": order.status,
            "eligible": eligibility["eligible"],
            "reason": eligibility["reason"],
            "refund_id": refund.refund_id if refund else None,
        })
    return result
