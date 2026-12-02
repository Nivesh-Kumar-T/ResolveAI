from sqlalchemy import CheckConstraint, Column, DateTime, Integer, String, Table, Uuid, func

from app.database import Base

orders = Table(
    "testbed_orders", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("item", String(24), nullable=False),
    Column("amount_cents", Integer, CheckConstraint("amount_cents > 0"), nullable=False),
    Column("state", String(12), CheckConstraint("state IN ('pending', 'paid')"), nullable=False),
    Column("payment_id", Uuid),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)

payments = Table(
    "testbed_payments", Base.metadata,
    Column("order_id", Uuid, primary_key=True),
    Column("id", Uuid, unique=True, nullable=False),
    Column("amount_cents", Integer, CheckConstraint("amount_cents > 0"), nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)
