from sqlalchemy import Column, Integer, String, DateTime, Float, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class AgentRun(Base):
    """One refund-agent conversation turn and the ordered steps it took."""

    __tablename__ = "agent_runs"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(String(100), unique=True, nullable=False, index=True)
    team_id = Column(String(100), nullable=False, index=True)
    message = Column(Text, nullable=False)
    reply = Column(Text, nullable=True)
    status = Column(String(30), nullable=False)
    error = Column(Text, nullable=True)
    latency_ms = Column(Float, nullable=False)
    # Model steps carry the gateway request_id, which links to traces.request_id.
    steps = Column(JSONB, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
