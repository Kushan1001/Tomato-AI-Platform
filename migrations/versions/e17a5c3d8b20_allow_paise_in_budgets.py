"""allow paise in budgets

Revision ID: e17a5c3d8b20
Revises: d92e6b1c7f48
"""
import sqlalchemy as sa
from alembic import op

revision = "e17a5c3d8b20"
down_revision = "d92e6b1c7f48"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("teams", "monthly_budget_inr", type_=sa.Numeric(14, 4), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("teams", "monthly_budget_inr", type_=sa.Integer(), existing_nullable=False)
