"""transactions.card_credit_kind: what the bank says a credit on a card is

Revision ID: 187
Revises: 186

"refund" or "payment" (ADR 0155). Null for every existing row: a synced one
takes it when the bank lists the entry again, and until then the bill reads
its transfer pair and category, as before.
"""
import sqlalchemy as sa

from alembic import op

revision = "187"
down_revision = "186"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("card_credit_kind", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "card_credit_kind")
