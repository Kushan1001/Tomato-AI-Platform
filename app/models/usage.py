from sqlalchemy import Column, Integer, String, DateTime, Numeric
from sqlalchemy.sql import func

from app.core.database import Base


class UsageLog(Base):

    __tablename__ = "usage_logs"

    id = Column(Integer, primary_key=True, index=True)
    team_id = Column(String(100), nullable=False, index=True)
    api_key_id = Column(String(100), nullable=True)
    provider = Column(String(50), nullable=False)
    model = Column(String(100), nullable=False)
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    cost_inr = Column(Numeric(12, 6), default=0)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True
    )