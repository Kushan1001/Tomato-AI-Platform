from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class PromptVersion(Base):

    __tablename__ = "prompt_versions"

    id = Column(Integer, primary_key=True, index=True)

    prompt_id = Column(
        Integer,
        ForeignKey("prompts.id"),
        nullable=False,
        index=True
    )

    version = Column(Integer, nullable=False)

    template = Column(Text, nullable=False)

    variables = Column(JSONB, nullable=False, default=list)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )