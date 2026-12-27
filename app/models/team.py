
from sqlalchemy import Column, Integer, String, DateTime, JSON
from sqlalchemy.sql import func

from app.core.database import Base


class Team(Base):

    __tablename__ = "teams"

    id = Column(Integer, primary_key=True, index=True)

    team_id = Column(String(100), unique=True, nullable=False)

    team_name = Column(String(200), nullable=False)

    monthly_token_budget = Column(
        Integer,
        nullable=False,
        default=1000000
    )

    monthly_budget_inr = Column(
        Integer,
        nullable=False,
        default=10000
    )

    rpm_limit = Column(
        Integer,
        nullable=False,
        default=60
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
