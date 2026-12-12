"""category spending type: how flexible a category's spending is (ADR 0119)

Fixed, essential variable, reducible or cuttable. The default categories get
the suggested type where the column is still empty; the values are written
here, not read from the defaults file, so this migration never changes.

Revision ID: 175
Revises: 174
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "175"
down_revision: Union[str, None] = "174"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SUGGESTED = {
    "housing": "fixed",
    "education": "fixed",
    "taxes": "fixed",
    "groceries": "essential_variable",
    "transport": "essential_variable",
    "health": "essential_variable",
    "food": "reducible",
    "shopping": "reducible",
    "personal_care": "reducible",
    "leisure": "cuttable",
    "subscriptions": "cuttable",
    "donations": "cuttable",
}


def upgrade() -> None:
    op.add_column("categories", sa.Column("spending_type", sa.String(24), nullable=True))
    backfill()


def backfill() -> None:
    """The suggested type on the default categories still without one."""
    statement = sa.text(
        "UPDATE categories SET spending_type = :spending_type "
        "WHERE source_key = :source_key AND spending_type IS NULL"
    )
    for source_key, spending_type in _SUGGESTED.items():
        op.execute(statement.bindparams(source_key=source_key, spending_type=spending_type))


def downgrade() -> None:
    op.drop_column("categories", "spending_type")
