"""card recurring hidden: the habits and subscriptions a person marked "not this"

Revision ID: 195
Revises: 194
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "195"
down_revision: Union[str, None] = "194"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "card_recurring_hidden",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(255), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "key", name="uq_card_recurring_hidden_key"),
    )
    op.create_index("ix_card_recurring_hidden_workspace_id", "card_recurring_hidden", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_card_recurring_hidden_workspace_id", table_name="card_recurring_hidden")
    op.drop_table("card_recurring_hidden")
