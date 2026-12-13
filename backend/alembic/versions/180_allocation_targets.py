"""allocation targets: the share of the portfolio meant for each asset class (ADR 0135)

Revision ID: 180
Revises: 179
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "180"
down_revision: Union[str, None] = "179"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "allocation_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("asset_class", sa.String(30), nullable=False),
        sa.Column("target_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "asset_class", name="uq_allocation_targets_class"),
    )
    op.create_index("ix_allocation_targets_workspace_id", "allocation_targets", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_allocation_targets_workspace_id", table_name="allocation_targets")
    op.drop_table("allocation_targets")
