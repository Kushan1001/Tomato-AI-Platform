"""add route and requested model to traces

Revision ID: b7f3e2a96c14
Revises: a41d7c0b9e52
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7f3e2a96c14"
down_revision: Union[str, Sequence[str], None] = "a41d7c0b9e52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("traces", sa.Column("route", sa.String(length=100), nullable=True))
    op.add_column("traces", sa.Column("requested_model", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("traces", "requested_model")
    op.drop_column("traces", "route")
