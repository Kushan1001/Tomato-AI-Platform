
from sqlalchemy import Column, Integer, String, DateTime, Numeric, ForeignKey
from sqlalchemy.sql import func

from app.core.database import Base


class BudgetReservation(Base):

    __tablename__ = "budget_reservations"

    reservation_id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    team_id = Column(
        String(100),
        ForeignKey("teams.team_id"),
        nullable=False,
        index=True
    )

    estimated_tokens = Column(
        Integer,
        nullable=False
    )

    estimated_cost_inr = Column(
        Numeric(12, 6),
        nullable=False
    )

    status = Column(
        String(20),
        nullable=False,
        default="reserved"
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )
