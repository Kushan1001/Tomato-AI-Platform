
from sqlalchemy import (
    Column,
    Integer,
    Boolean,
    ForeignKey,
    Numeric,
    DateTime,
    Text
)

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class EvalResult(Base):
    __tablename__ = "eval_results"

    id = Column(Integer, primary_key=True, index=True)

    eval_run_id = Column(
        Integer,
        ForeignKey("eval_runs.id"),
        nullable=False,
        index=True
    )

    eval_case_id = Column(
        Integer,
        ForeignKey("eval_cases.id"),
        nullable=False
    )

    generated_output = Column(JSONB, nullable=True)

    # Exact-match evaluation
    is_correct = Column(Boolean, nullable=True)
    accuracy_score = Column(Numeric(5, 2), nullable=True)

    # Decision evaluation
    decision_correct = Column(Boolean, nullable=True)

    decision_accuracy_score = Column(
        Numeric(5, 2),
        nullable=True
    )

    # Semantic evaluation
    semantic_score = Column(Numeric(5, 2), nullable=True)
    semantic_reason = Column(Text, nullable=True)

    latency_ms = Column(Numeric(12, 2), nullable=True)
    cost_inr = Column(Numeric(12, 6), nullable=True)
    error = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
