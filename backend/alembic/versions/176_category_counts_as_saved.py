"""category counts as saved: money moved out under it is set aside

The "saved" line of Income × Consumption reads it, with transfers into
savings accounts and payments into assets. The default Investments category
gets it.

Revision ID: 176
Revises: 175
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "176"
down_revision: Union[str, None] = "175"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("counts_as_saved", sa.Boolean(), nullable=False, server_default="false"),
    )
    backfill()


def backfill() -> None:
    """The default Investments category counts as saved."""
    op.execute(
        "UPDATE categories SET counts_as_saved = true "
        "WHERE source_key = 'investments' AND treat_as_transfer = true"
    )


def downgrade() -> None:
    op.drop_column("categories", "counts_as_saved")
