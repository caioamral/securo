"""asset commitments: recurring transactions that pay into an asset (ADR 0091)

Revision ID: 168
Revises: 167
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "168"
down_revision: Union[str, None] = "167"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "recurring_transactions",
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_recurring_transactions_asset_id", "recurring_transactions", ["asset_id"]
    )
    op.create_foreign_key(
        "fk_recurring_transactions_asset_id_assets",
        "recurring_transactions",
        "assets",
        ["asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "assets",
        sa.Column("committed_amount", sa.Numeric(precision=15, scale=2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assets", "committed_amount")
    op.drop_constraint(
        "fk_recurring_transactions_asset_id_assets", "recurring_transactions", type_="foreignkey"
    )
    op.drop_index("ix_recurring_transactions_asset_id", table_name="recurring_transactions")
    op.drop_column("recurring_transactions", "asset_id")
