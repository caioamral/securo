"""credit_card_bills.payments: the payments the provider lists on a bill

Revision ID: 188
Revises: 187

Null for every existing bill (ADR 0157): the next sync that lists the bill
fills it, and until then the payment credits on the card settle it.
"""
import sqlalchemy as sa

from alembic import op

revision = "188"
down_revision = "187"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("credit_card_bills", sa.Column("payments", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("credit_card_bills", "payments")
