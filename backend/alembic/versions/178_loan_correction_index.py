"""loan correction index: the index a loan's balance is corrected by (ADR 0127)

TR, IPCA, INCC, IGP-M or other. Declared by the person, never computed: it
tells the schedule that a balance above the contract is the correction, not a
payment behind. Empty on every existing loan.

Revision ID: 178
Revises: 177
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "178"
down_revision: Union[str, None] = "177"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("loan_index", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "loan_index")
