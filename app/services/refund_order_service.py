import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.order import Order, Refund


REFUND_SYSTEM_PROMPT = """You are Tomato's customer refund assistant.
Help customers check their order and refund status. Use the provided tools
when order information or refund actions are needed. Never claim a refund was
processed unless the refund tool returned a successful confirmation. Explain
in plain language when an order is not eligible. Never invent order details.
A refund is allowed only when the backend eligibility tool says eligible.
Ask for an order ID if the customer has not provided one.
"""

REFUND_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Look up an order using its order ID.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": "Check whether an order can be refunded under the refund policy.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "process_refund",
            "description": "Process a refund only after the customer asks for it and the order is eligible.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string"}
                },
                "required": ["order_id"],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_refund_status",
            "description": "Get the latest refund status for an order.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False
            }
        }
    }
]


REFUND_WINDOW_DAYS = 30


def _order_dict(order: Order) -> dict:
    return {
        "order_id": order.order_id,
        "customer_id": order.customer_id,
        "customer_name": order.customer_name,
        "product_name": order.product_name,
        "amount": float(order.amount),
        "currency": order.currency,
        "status": order.status,
        "ordered_at": order.ordered_at.isoformat(),
        "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
    }


def get_order(db: Session, order_id: str) -> dict:
    order = db.query(Order).filter(Order.order_id == order_id.strip().upper()).first()
    if not order:
        return {"found": False, "message": "Order not found."}
    return {"found": True, "order": _order_dict(order)}


def check_refund_eligibility(db: Session, order_id: str) -> dict:
    order = db.query(Order).filter(Order.order_id == order_id.strip().upper()).first()
    if not order:
        return {"eligible": False, "reason": "Order not found."}

    existing = db.query(Refund).filter(
        Refund.order_id == order.order_id,
        Refund.status.in_(["processed", "pending"])
    ).first()
    if existing:
        return {"eligible": False, "reason": "A refund has already been requested or processed.", "refund_id": existing.refund_id}

    if order.status.lower() not in {"delivered", "completed"}:
        return {"eligible": False, "reason": "Only delivered orders are eligible for a refund."}

    delivery_date = order.delivered_at or order.ordered_at
    if delivery_date.tzinfo is None:
        delivery_date = delivery_date.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - delivery_date
    # The gateway's PII filter hides dates, so give the model plain day counts.
    window = {"days_since_delivery": age.days, "refund_window_days": REFUND_WINDOW_DAYS}
    if age > timedelta(days=REFUND_WINDOW_DAYS):
        return {"eligible": False, "reason": "The refund window has expired.", **window}

    return {"eligible": True, "reason": "Order is within the refund window and has not been refunded.", "refund_amount": float(order.amount), "currency": order.currency, **window}


def process_refund(db: Session, order_id: str, reason: str | None = None) -> dict:
    # Recheck all rules immediately before writing to prevent the LLM bypassing policy.
    eligibility = check_refund_eligibility(db, order_id)
    if not eligibility["eligible"]:
        return {"processed": False, "reason": eligibility["reason"]}

    order = db.query(Order).filter(Order.order_id == order_id.strip().upper()).with_for_update().first()
    # Recheck after obtaining the row lock to reduce duplicate-refund races.
    eligibility = check_refund_eligibility(db, order_id)
    if not eligibility["eligible"]:
        db.rollback()
        return {"processed": False, "reason": eligibility["reason"]}

    refund = Refund(
        refund_id=f"RF-{uuid.uuid4().hex[:12].upper()}",
        order_id=order.order_id,
        customer_id=order.customer_id,
        amount=Decimal(str(order.amount)),
        status="processed",
        reason=reason,
    )
    db.add(refund)
    order.status = "refunded"
    db.commit()
    db.refresh(refund)
    return {
        "processed": True,
        "refund_id": refund.refund_id,
        "order_id": refund.order_id,
        "amount": float(refund.amount),
        "currency": order.currency,
        "status": refund.status,
    }


def get_refund_status(db: Session, order_id: str) -> dict:
    refund = db.query(Refund).filter(Refund.order_id == order_id.strip().upper()).order_by(Refund.created_at.desc()).first()
    if not refund:
        return {"found": False, "message": "No refund record exists for this order."}
    return {
        "found": True,
        "refund_id": refund.refund_id,
        "order_id": refund.order_id,
        "amount": float(refund.amount),
        "status": refund.status,
        "reason": refund.reason,
    }


def execute_refund_tool(db: Session, name: str, arguments: dict) -> dict:
    order_id = arguments.get("order_id", "")
    if not isinstance(order_id, str) or not order_id.strip():
        return {"error": "A valid order_id is required."}

    if name == "get_order":
        return get_order(db, order_id)
    if name == "check_refund_eligibility":
        return check_refund_eligibility(db, order_id)
    if name == "process_refund":
        return process_refund(db, order_id, arguments.get("reason"))
    if name == "get_refund_status":
        return get_refund_status(db, order_id)
    return {"error": f"Unknown tool: {name}"}


async def run_refund_agent(
    db: Session,
    message: str,
    authorization: str,
    gateway_url: str,
    model: str = "auto",
    steps: list | None = None,
    system_prompt: str = REFUND_SYSTEM_PROMPT,
) -> dict:
    """Run a bounded tool-calling loop. All model calls go through the Tomato gateway.

    Each model and tool step is appended to `steps`, so the caller still has
    the trace if the run fails part-way.
    """
    steps = [] if steps is None else steps
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": message},
    ]
    headers = {"Authorization": authorization, "Content-Type": "application/json"}
    tool_calls_executed = 0

    async with httpx.AsyncClient(timeout=90.0) as client:
        for _ in range(6):
            started = time.perf_counter()
            response = await client.post(
                f"{gateway_url.rstrip('/')}/v1/chat/completions",
                headers=headers,
                json={"model": model, "messages": messages, "tools": REFUND_TOOLS, "tool_choice": "auto", "stream": False},
            )
            step = {
                "type": "model",
                "request_id": response.headers.get("X-Request-ID"),
                "status_code": response.status_code,
                "latency_ms": (time.perf_counter() - started) * 1000,
                "model": None,
                "requested_tools": [],
            }
            steps.append(step)
            if response.status_code >= 400:
                raise HTTPException(status_code=response.status_code, detail={"gateway_error": response.text})

            payload = response.json()
            step["model"] = payload.get("model")
            choices = payload.get("choices", [])
            if not choices:
                raise HTTPException(status_code=502, detail="Gateway returned no assistant choice")
            assistant_message = choices[0].get("message", {})
            tool_calls = assistant_message.get("tool_calls") or []
            step["requested_tools"] = [call.get("function", {}).get("name") for call in tool_calls]

            if not tool_calls:
                return {"reply": assistant_message.get("content") or "I could not generate a response.", "tool_calls": tool_calls_executed}

            messages.append({
                "role": "assistant",
                "content": assistant_message.get("content"),
                "tool_calls": tool_calls,
            })

            for tool_call in tool_calls:
                function = tool_call.get("function", {})
                tool_name = function.get("name")
                started = time.perf_counter()
                arguments = {}
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                    if not isinstance(arguments, dict):
                        raise ValueError
                except ValueError:
                    arguments = {}
                    result = {"error": "Tool arguments were not a valid JSON object."}
                else:
                    result = execute_refund_tool(db, tool_name, arguments)
                tool_calls_executed += 1
                steps.append({
                    "type": "tool",
                    "name": tool_name,
                    "arguments": arguments,
                    "result": result,
                    "latency_ms": (time.perf_counter() - started) * 1000,
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.get("id"),
                    "name": tool_name,
                    "content": json.dumps(result, ensure_ascii=False),
                })

    raise HTTPException(status_code=502, detail="Refund agent exceeded its maximum tool-calling steps")
