"""add team policies, agent prompt and shadow results

Revision ID: d92e6b1c7f48
Revises: c5d81f4e7a30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d92e6b1c7f48"
down_revision: Union[str, Sequence[str], None] = "c5d81f4e7a30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TEAM_COLUMNS = ["routing_policy", "blocked_categories", "agent_prompt_id", "shadow_model", "shadow_percent"]


def upgrade() -> None:
    op.add_column("teams", sa.Column("routing_policy", sa.String(length=30), nullable=True))
    op.add_column("teams", sa.Column("blocked_categories", postgresql.JSONB(none_as_null=True), nullable=True))
    op.add_column("teams", sa.Column("agent_prompt_id", sa.Integer(), nullable=True))
    op.add_column("teams", sa.Column("shadow_model", sa.String(length=100), nullable=True))
    op.add_column("teams", sa.Column("shadow_percent", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "shadow_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.String(length=100), nullable=False),
        sa.Column("team_id", sa.String(length=100), nullable=False),
        sa.Column("primary_model", sa.String(length=100), nullable=False),
        sa.Column("primary_latency_ms", sa.Float(), nullable=False),
        sa.Column("primary_output_tokens", sa.Integer(), nullable=False),
        sa.Column("primary_cost_inr", sa.Numeric(12, 6), nullable=False),
        sa.Column("candidate_model", sa.String(length=100), nullable=False),
        sa.Column("candidate_latency_ms", sa.Float(), nullable=False),
        sa.Column("candidate_output_tokens", sa.Integer(), nullable=False),
        sa.Column("candidate_cost_inr", sa.Numeric(12, 6), nullable=False),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("error", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_shadow_results_request_id", "shadow_results", ["request_id"])
    op.create_index("ix_shadow_results_team_id", "shadow_results", ["team_id"])
    op.create_index("ix_shadow_results_created_at", "shadow_results", ["created_at"])


def downgrade() -> None:
    op.drop_table("shadow_results")
    for column in reversed(TEAM_COLUMNS):
        op.drop_column("teams", column)
