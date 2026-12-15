"""group member pays_on_day: the day of the month a person pays what they owe (ADR 0175)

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
    op.add_column("group_members", sa.Column("pays_on_day", sa.SmallInteger(), nullable=True))
    op.add_column("group_members", sa.Column("charges_until_day", sa.SmallInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("group_members", "charges_until_day")
    op.drop_column("group_members", "pays_on_day")
