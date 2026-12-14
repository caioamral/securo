"""asset group quotas: how many quotas a consortium group has (ADR 0162)

Revision ID: 190
Revises: 189
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "190"
down_revision: Union[str, None] = "189"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("group_quotas", sa.Integer(), nullable=True))
    op.add_column("assets", sa.Column("held_quotas", sa.Numeric(6, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("assets", "held_quotas")
    op.drop_column("assets", "group_quotas")
