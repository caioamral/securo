"""asset contributions: transactions linked to the asset they pay into (ADR 0090)

Revision ID: 167
Revises: 166
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "167"
down_revision: Union[str, None] = "166"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_transactions_asset_id", "transactions", ["asset_id"])
    op.create_foreign_key(
        "fk_transactions_asset_id_assets",
        "transactions",
        "assets",
        ["asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "assets",
        sa.Column("contributed_amount", sa.Numeric(precision=15, scale=2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assets", "contributed_amount")
    op.drop_constraint("fk_transactions_asset_id_assets", "transactions", type_="foreignkey")
    op.drop_index("ix_transactions_asset_id", table_name="transactions")
    op.drop_column("transactions", "asset_id")
