"""category third party: the money under it is someone else's, advanced and paid back

A partner's or a company's expenses on the person's account or card, repaid by
transfer. The planning views will read it to keep those rows out of
consumption and income (ADR 0163). Nothing is backfilled: no category is
someone else's until the person says so.

Revision ID: 191
Revises: 190
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "191"
down_revision: Union[str, None] = "190"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("third_party", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("categories", "third_party")
