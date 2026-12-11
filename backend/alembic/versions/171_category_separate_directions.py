"""a category can show what came in and what went out apart, and its budgets
say which side they plan (ADR 0107)

Revision ID: 171
Revises: 170
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "171"
down_revision: Union[str, None] = "170"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("separate_directions", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "budgets",
        sa.Column("direction", sa.String(length=8), nullable=False, server_default="auto"),
    )
    op.create_check_constraint(
        "ck_budgets_direction", "budgets", "direction IN ('auto', 'inflow', 'outflow')"
    )
    op.drop_constraint("uq_budget_per_category_month_type", "budgets", type_="unique")
    op.create_unique_constraint(
        "uq_budget_per_category_month_type",
        "budgets",
        ["user_id", "category_id", "month", "is_recurring", "direction"],
    )


def downgrade() -> None:
    op.execute("DELETE FROM budgets WHERE direction = 'inflow'")
    op.drop_constraint("uq_budget_per_category_month_type", "budgets", type_="unique")
    op.create_unique_constraint(
        "uq_budget_per_category_month_type",
        "budgets",
        ["user_id", "category_id", "month", "is_recurring"],
    )
    op.drop_constraint("ck_budgets_direction", "budgets", type_="check")
    op.drop_column("budgets", "direction")
    op.drop_column("categories", "separate_directions")
