"""month closes: the months a workspace closed (ADR 0086)

Revision ID: 165
Revises: 164
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "165"
down_revision: Union[str, None] = "164"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "month_closes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column(
            "closed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decisions", sa.JSON(), nullable=True),
        sa.UniqueConstraint("workspace_id", "month", name="uq_month_closes_month"),
    )
    op.create_index("ix_month_closes_workspace_id", "month_closes", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_month_closes_workspace_id", table_name="month_closes")
    op.drop_table("month_closes")
