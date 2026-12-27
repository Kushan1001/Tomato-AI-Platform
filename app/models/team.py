
from sqlalchemy import Column, Integer, Numeric, String, DateTime
from sqlalchemy.dialects.postgresql import JSONB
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
        Numeric(14, 4),
        nullable=False,
        default=10000
    )

    rpm_limit = Column(
        Integer,
        nullable=False,
        default=60
    )

    # None means the default: DEFAULT_ROUTING_POLICY, and every topic blocked.
    routing_policy = Column(String(30), nullable=True)
    blocked_categories = Column(JSONB(none_as_null=True), nullable=True)

    # Prompt whose active version instructs the refund agent.
    agent_prompt_id = Column(Integer, nullable=True)

    # Candidate model ("provider:model") that receives a share of live traffic.
    shadow_model = Column(String(100), nullable=True)
    shadow_percent = Column(Integer, nullable=False, default=0, server_default="0")

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
