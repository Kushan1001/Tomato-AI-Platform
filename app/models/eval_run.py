
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Numeric
from sqlalchemy.sql import func

from app.core.database import Base


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id = Column(Integer, primary_key=True, index=True)

    prompt_version_id = Column(
        Integer,
        ForeignKey("prompt_versions.id"),
        nullable=False
    )

    dataset_id = Column(
        Integer,
        ForeignKey("eval_datasets.id"),
        nullable=False
    )

    model = Column(String(100), nullable=False)
    status = Column(String(30), nullable=False, default="pending")
    total_cases = Column(Integer, default=0)

    accuracy = Column(Numeric(5, 2), nullable=True)

    decision_accuracy = Column(
        Numeric(5, 2),
        nullable=True
    )

    semantic_accuracy = Column(Numeric(5, 2), nullable=True)

    average_latency_ms = Column(Numeric(12, 2), nullable=True)
    total_cost_inr = Column(Numeric(12, 6), default=0)

    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
