"""card recurring merges: card habits the person counts together

Revision ID: 193
Revises: 192
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "193"
down_revision: Union[str, None] = "192"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "card_recurring_merges",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("brand", sa.String(255), nullable=False),
        sa.Column("into_brand", sa.String(255), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "brand", name="uq_card_recurring_merges_brand"),
    )
    op.create_index("ix_card_recurring_merges_workspace_id", "card_recurring_merges", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_card_recurring_merges_workspace_id", table_name="card_recurring_merges")
    op.drop_table("card_recurring_merges")
