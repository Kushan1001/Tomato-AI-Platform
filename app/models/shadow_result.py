from sqlalchemy import Column, Integer, String, DateTime, Float, Numeric
from sqlalchemy.sql import func

from app.core.database import Base


class ShadowResult(Base):
    """One request answered by the live model and, unseen by the user, a candidate.

    Only measurements are stored, never the prompt or either answer.
    """

    __tablename__ = "shadow_results"

    id = Column(Integer, primary_key=True)
    request_id = Column(String(100), nullable=False, index=True)
    team_id = Column(String(100), nullable=False, index=True)

    primary_model = Column(String(100), nullable=False)
    primary_latency_ms = Column(Float, nullable=False)
    primary_output_tokens = Column(Integer, nullable=False)
    primary_cost_inr = Column(Numeric(12, 6), nullable=False)

    candidate_model = Column(String(100), nullable=False)
    candidate_latency_ms = Column(Float, nullable=False)
    candidate_output_tokens = Column(Integer, nullable=False, default=0)
    candidate_cost_inr = Column(Numeric(12, 6), nullable=False, default=0)

    # Cosine similarity of the two answers' embeddings.
    similarity = Column(Float, nullable=True)
    error = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
