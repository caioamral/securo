"""reserved balances: the switch goes, each reserve is an asset now (ADR 0151)

Revision ID: 183
Revises: 182
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "183"
down_revision: Union[str, None] = "182"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("account_reserved_balances", "counts_in_net_worth")


def downgrade() -> None:
    op.add_column(
        "account_reserved_balances",
        sa.Column(
            "counts_in_net_worth",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
