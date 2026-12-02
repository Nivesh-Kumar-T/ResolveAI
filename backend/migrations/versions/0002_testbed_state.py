"""Create persistent order and simulated payment state."""

import sqlalchemy as sa
from alembic import op

revision = "0002_testbed_state"
down_revision = "0001_enable_pgvector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "testbed_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("item", sa.String(24), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("payment_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_cents > 0"),
        sa.CheckConstraint("state IN ('pending', 'paid')"),
    )
    op.create_table(
        "testbed_payments",
        sa.Column("order_id", sa.Uuid(), primary_key=True),
        sa.Column("id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_cents > 0"),
    )


def downgrade() -> None:
    op.drop_table("testbed_payments")
    op.drop_table("testbed_orders")
