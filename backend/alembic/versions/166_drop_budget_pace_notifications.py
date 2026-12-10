"""drop the budget pace notifications (ADR 0089)

Revision ID: 166
Revises: 165
"""

from typing import Sequence, Union

from alembic import op

revision: str = "166"
down_revision: Union[str, None] = "165"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'budget_pace'")


def downgrade() -> None:
    pass
