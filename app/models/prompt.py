from sqlalchemy import Column, ForeignKey, Integer, String, DateTime, UniqueConstraint
from sqlalchemy.sql import func

from app.core.database import Base


class Prompt(Base):

    __tablename__ = "prompts"
    __table_args__ = (
        UniqueConstraint("team_id", "name", name="uq_prompts_team_id_name"),
    )

    id = Column(Integer, primary_key=True, index=True)

    team_id = Column(String(100), ForeignKey("teams.team_id"), nullable=True, index=True)

    name = Column(String(200), nullable=False)

    description = Column(String(500), nullable=True)

    active_version_id = Column(
        Integer,
        nullable=True
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )