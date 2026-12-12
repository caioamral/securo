"""recurring follows last payment: a bill whose amount follows its last payment (ADR 0111)

Revision ID: 173
Revises: 172
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "173"
down_revision: Union[str, None] = "172"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "recurring_transactions",
        sa.Column(
            "follows_last_payment",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("recurring_transactions", "follows_last_payment")
