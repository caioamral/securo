"""transaction spending type override: a type of its own on one transaction (ADR 0124)

Empty means the transaction takes its category's spending type (ADR 0119).
Nothing is filled in: an override is only ever the person's choice.

Revision ID: 177
Revises: 176
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "177"
down_revision: Union[str, None] = "176"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions", sa.Column("spending_type_override", sa.String(24), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("transactions", "spending_type_override")
