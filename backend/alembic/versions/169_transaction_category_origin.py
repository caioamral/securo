"""transaction category origin: the rule or the person that set it (ADR 0100)

Revision ID: 169
Revises: 168
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "169"
down_revision: Union[str, None] = "168"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("category_source", sa.String(length=10), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("category_rule_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_transactions_category_rule_id", "transactions", ["category_rule_id"]
    )
    op.create_foreign_key(
        "fk_transactions_category_rule_id_rules",
        "transactions",
        "rules",
        ["category_rule_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_transactions_category_rule_id_rules", "transactions", type_="foreignkey"
    )
    op.drop_index("ix_transactions_category_rule_id", table_name="transactions")
    op.drop_column("transactions", "category_rule_id")
    op.drop_column("transactions", "category_source")
