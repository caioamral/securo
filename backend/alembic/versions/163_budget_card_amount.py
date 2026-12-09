"""a budget says how much of it is paid on a card (ADR 0080)

Revision ID: 163
Revises: 162
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "163"
down_revision: Union[str, None] = "162"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "budgets",
        sa.Column("card_amount", sa.Numeric(precision=15, scale=2), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("budgets", "card_amount")
