"""asset incomes: the payout credits each holding paid into an account (ADR 0139)

Revision ID: 181
Revises: 180
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "181"
down_revision: Union[str, None] = "180"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "asset_incomes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(15, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("transaction_id", name="asset_incomes_transaction_id_key"),
    )
    op.create_index("ix_asset_incomes_workspace_id", "asset_incomes", ["workspace_id"])
    op.create_index("ix_asset_incomes_asset_id", "asset_incomes", ["asset_id"])


def downgrade() -> None:
    op.drop_index("ix_asset_incomes_asset_id", table_name="asset_incomes")
    op.drop_index("ix_asset_incomes_workspace_id", table_name="asset_incomes")
    op.drop_table("asset_incomes")
