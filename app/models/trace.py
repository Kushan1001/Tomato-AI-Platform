
from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Numeric,
    Boolean,
    Float
)
from sqlalchemy.sql import func

from app.core.database import Base


class Trace(Base):

    __tablename__ = "traces"

    id = Column(Integer, primary_key=True, index=True)

    request_id = Column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )

    team_id = Column(String(100), nullable=False, index=True)
    api_key_id = Column(String(100), nullable=True)

    # Endpoint called, and the model the caller asked for ("auto" or a fixed one).
    route = Column(String(100), nullable=True)
    requested_model = Column(String(100), nullable=True)

    provider = Column(String(50), nullable=True)
    model = Column(String(100), nullable=True)

    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)

    cost_inr = Column(Numeric(12, 6), default=0)

    latency_ms = Column(Float, nullable=False)

    cache_hit = Column(Boolean, default=False)
    fallback_used = Column(Boolean, default=False)

    status_code = Column(Integer, nullable=False)
    error_type = Column(String(100), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True
    )
