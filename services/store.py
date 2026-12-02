from uuid import UUID, uuid4

import psycopg
from sqlalchemy import Engine, QueuePool, create_engine, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.settings import Settings
from app.testbed_schema import orders, payments
from services.contracts import PRICES, CreateOrder, OrderState, PaymentRequest, PaymentState

DATABASE_ERRORS = (SQLAlchemyError, psycopg.OperationalError)


def create_testbed_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url, pool_size=4, max_overflow=0, pool_timeout=0.5,
        pool_pre_ping=True, connect_args={"connect_timeout": 2, "options": "-c statement_timeout=1500"},
    )


def connect_to_unavailable_test_socket() -> None:
    # Only the service container's own loopback is used for the connection failure.
    with psycopg.connect(host="127.0.0.1", port=1, connect_timeout=1):
        raise RuntimeError("The designated test socket unexpectedly accepted a connection")


class Store:
    def __init__(self, engine: Engine):
        self.engine = engine

    def healthy(self) -> bool:
        with self.engine.connect() as connection:
            return connection.execute(text("SELECT 1")).scalar_one() == 1

    def pool_usage(self) -> tuple[int, int]:
        pool = self.engine.pool
        if isinstance(pool, QueuePool):
            return pool.checkedout(), pool.checkedin()
        return 0, 0

    def create_order(self, order: CreateOrder) -> OrderState:
        with self.engine.begin() as connection:
            connection.execute(insert(orders).values(
                id=order.id, item=order.item, state="pending", amount_cents=PRICES[order.item],
            ).on_conflict_do_nothing(index_elements=[orders.c.id]))
            row = connection.execute(select(orders).where(orders.c.id == order.id)).mappings().one()
        return OrderState.model_validate({key: row[key] for key in OrderState.model_fields})

    def read_order(self, order_id: UUID) -> OrderState | None:
        with self.engine.connect() as connection:
            row = connection.execute(select(orders).where(orders.c.id == order_id)).mappings().one_or_none()
        if row is None:
            return None
        return OrderState.model_validate({key: row[key] for key in OrderState.model_fields})

    def mark_paid(self, order_id: UUID, payment_id: UUID) -> OrderState:
        with self.engine.begin() as connection:
            row = connection.execute(update(orders).where(orders.c.id == order_id).values(
                state="paid", payment_id=payment_id,
            ).returning(orders)).mappings().one()
        return OrderState.model_validate({key: row[key] for key in OrderState.model_fields})

    def simulate_payment(self, payment: PaymentRequest) -> PaymentState:
        with self.engine.begin() as connection:
            connection.execute(insert(payments).values(
                order_id=payment.order_id, id=uuid4(), amount_cents=payment.amount_cents,
            ).on_conflict_do_nothing(index_elements=[payments.c.order_id]))
            row = connection.execute(select(payments).where(
                payments.c.order_id == payment.order_id,
            )).mappings().one()
        return PaymentState.model_validate({key: row[key] for key in PaymentState.model_fields})
