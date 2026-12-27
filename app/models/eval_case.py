from sqlalchemy import Column, Integer, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class EvalCase(Base):

    __tablename__ = "eval_cases"

    id = Column(Integer, primary_key=True, index=True)

    dataset_id = Column(
        Integer,
        ForeignKey("eval_datasets.id"),
        nullable=False,
        index=True
    )

    input_data = Column(JSONB, nullable=False)

    expected_output = Column(JSONB, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )