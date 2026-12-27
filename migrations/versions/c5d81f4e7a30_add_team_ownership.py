"""give prompts and eval datasets an owning team

Rows that existed before this migration have no owner and are visible to
no team until team_id is set. Evaluation runs belong to their prompt's team.

Revision ID: c5d81f4e7a30
Revises: b7f3e2a96c14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5d81f4e7a30"
down_revision: Union[str, Sequence[str], None] = "b7f3e2a96c14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("prompts", "eval_datasets"):
        op.add_column(table, sa.Column("team_id", sa.String(length=100), nullable=True))
        op.create_foreign_key(f"{table}_team_id_fkey", table, "teams", ["team_id"], ["team_id"])
        op.create_index(f"ix_{table}_team_id", table, ["team_id"])

    # Names only need to be unique within a team.
    op.drop_constraint("prompts_name_key", "prompts", type_="unique")
    op.create_unique_constraint("uq_prompts_team_id_name", "prompts", ["team_id", "name"])


def downgrade() -> None:
    op.drop_constraint("uq_prompts_team_id_name", "prompts", type_="unique")
    op.create_unique_constraint("prompts_name_key", "prompts", ["name"])

    for table in ("prompts", "eval_datasets"):
        op.drop_index(f"ix_{table}_team_id", table_name=table)
        op.drop_constraint(f"{table}_team_id_fkey", table, type_="foreignkey")
        op.drop_column(table, "team_id")
