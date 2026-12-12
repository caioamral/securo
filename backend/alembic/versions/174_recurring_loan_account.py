"""recurring loan account: a bill that pays a loan, its payments split into principal and interest (ADR 0115)

Revision ID: 174
Revises: 173
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "174"
down_revision: Union[str, None] = "173"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "recurring_transactions",
        sa.Column("loan_account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_recurring_transactions_loan_account_id",
        "recurring_transactions",
        ["loan_account_id"],
    )
    op.create_foreign_key(
        "fk_recurring_transactions_loan_account_id_accounts",
        "recurring_transactions",
        "accounts",
        ["loan_account_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_recurring_transactions_loan_account_id_accounts",
        "recurring_transactions",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_recurring_transactions_loan_account_id", table_name="recurring_transactions"
    )
    op.drop_column("recurring_transactions", "loan_account_id")
