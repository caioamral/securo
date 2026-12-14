"""reserved balances: the person's choice to count one in net worth (ADR 0162)

Revision ID: 182
Revises: 181
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "182"
down_revision: Union[str, None] = "181"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "account_reserved_balances",
        sa.Column(
            "counts_in_net_worth",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("account_reserved_balances", "counts_in_net_worth")
