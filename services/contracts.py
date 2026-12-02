from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Item = Literal["book", "cable", "mouse"]
Role = Literal["gateway", "order", "payment"]
ROLES = get_args(Role)
PRICES: dict[Item, int] = {"book": 1299, "cable": 799, "mouse": 2199}


class CreateOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    item: Item


class OrderState(CreateOrder):
    amount_cents: int = Field(gt=0)
    state: Literal["pending", "paid"]
    payment_id: UUID | None


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    amount_cents: int = Field(gt=0, le=100_000)


class PaymentState(PaymentRequest):
    id: UUID
