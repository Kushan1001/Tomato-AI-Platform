
from decimal import Decimal

from sqlalchemy import func, select

from app.models.team import Team
from app.models.usage import UsageLog
from app.models.budget_reservation import BudgetReservation


def get_monthly_usage(db, team_id):
    """Return actual monthly token and spending usage."""

    month_start = db.query(
        func.date_trunc("month", func.now())
    ).scalar()

    result = db.query(
        func.coalesce(func.sum(UsageLog.total_tokens), 0),
        func.coalesce(func.sum(UsageLog.cost_inr), 0)
    ).filter(
        UsageLog.team_id == team_id,
        UsageLog.created_at >= month_start
    ).first()

    return {
        "total_tokens": int(result[0]),
        "total_cost_inr": Decimal(str(result[1]))
    }


def reserve_budget(db, team_id, estimated_tokens, estimated_cost):
    """
    Reserve estimated tokens and spending before provider execution.

    Locking the team row prevents concurrent requests from
    simultaneously reserving the same available budget.

    Returns (reservation_id, None) or (None, error).
    """

    try:
        team = (
            db.query(Team)
            .filter(Team.team_id == team_id)
            .with_for_update()
            .first()
        )

        if not team:
            raise ValueError("Team not found")

        # One query, because every other request of the team waits for this lock.
        month_start = func.date_trunc("month", func.now())

        def month_total(column, *conditions):
            return (
                select(func.coalesce(func.sum(column), 0))
                .where(*conditions)
                .scalar_subquery()
            )

        used = (
            UsageLog.team_id == team_id,
            UsageLog.created_at >= month_start
        )
        reserved = (
            BudgetReservation.team_id == team_id,
            BudgetReservation.status == "reserved",
            BudgetReservation.created_at >= month_start
        )

        used_tokens, used_cost, reserved_tokens, reserved_cost = db.execute(
            select(
                month_total(UsageLog.total_tokens, *used),
                month_total(UsageLog.cost_inr, *used),
                month_total(BudgetReservation.estimated_tokens, *reserved),
                month_total(BudgetReservation.estimated_cost_inr, *reserved)
            )
        ).one()

        projected_tokens = (
            int(used_tokens) + int(reserved_tokens) + estimated_tokens
        )

        projected_cost = (
            Decimal(str(used_cost))
            + Decimal(str(reserved_cost))
            + Decimal(str(estimated_cost))
        )

        if projected_tokens > team.monthly_token_budget:
            return None, "token_budget_exceeded"

        if projected_cost > Decimal(str(team.monthly_budget_inr)):
            return None, "spending_budget_exceeded"

        reservation = BudgetReservation(
            team_id=team_id,
            estimated_tokens=estimated_tokens,
            estimated_cost_inr=estimated_cost,
            status="reserved"
        )

        db.add(reservation)
        db.flush()
        reservation_id = reservation.reservation_id
        db.commit()

        return reservation_id, None

    except Exception:
        db.rollback()
        raise


def settle_reservation(db, reservation_id):
    """Mark a successfully accounted reservation as settled."""

    try:
        reservation = (
            db.query(BudgetReservation)
            .filter(
                BudgetReservation.reservation_id == reservation_id
            )
            .with_for_update()
            .first()
        )

        if not reservation:
            raise ValueError("Reservation not found")

        if reservation.status != "reserved":
            raise ValueError("Reservation is not active")

        reservation.status = "settled"

        db.commit()
        db.refresh(reservation)

        return reservation

    except Exception:
        db.rollback()
        raise


def release_reservation(db, reservation_id):
    """Release a reservation when provider execution fails."""

    try:
        reservation = (
            db.query(BudgetReservation)
            .filter(
                BudgetReservation.reservation_id == reservation_id
            )
            .with_for_update()
            .first()
        )

        if not reservation:
            return None

        if reservation.status != "reserved":
            return reservation

        reservation.status = "released"

        db.commit()
        db.refresh(reservation)

        return reservation

    except Exception:
        db.rollback()
        raise
