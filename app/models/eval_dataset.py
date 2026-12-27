from sqlalchemy import Column, ForeignKey, Integer, String, Text, DateTime
from sqlalchemy.sql import func

from app.core.database import Base


class EvalDataset(Base):

    __tablename__ = "eval_datasets"

    id = Column(Integer, primary_key=True, index=True)

    team_id = Column(String(100), ForeignKey("teams.team_id"), nullable=True, index=True)

    name = Column(String(200), nullable=False)

    description = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )