"""asset classification: the class, indexer and contracted rate a person sets (ADR 0132)

Empty on every existing asset: the class, indexer and rates are derived from
what the bank connection reported, the type and the name until someone says
otherwise.

Revision ID: 179
Revises: 178
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "179"
down_revision: Union[str, None] = "178"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("asset_class", sa.String(30), nullable=True))
    op.add_column("assets", sa.Column("indexer", sa.String(10), nullable=True))
    op.add_column("assets", sa.Column("indexer_pct", sa.Numeric(9, 4), nullable=True))
    op.add_column("assets", sa.Column("fixed_rate", sa.Numeric(9, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("assets", "fixed_rate")
    op.drop_column("assets", "indexer_pct")
    op.drop_column("assets", "indexer")
    op.drop_column("assets", "asset_class")
