import uuid
from typing import Literal

from pydantic import Field

from app.schemas import StrictModel

PaymentStatus = Literal["CREATED", "PENDING", "PAID", "FAILED", "CANCELLED", "REFUNDED"]


class TipInput(StrictModel):
    resource_id: uuid.UUID
    amount_minor: int = Field(ge=1, le=100000, strict=True)
    currency: Literal["CNY", "USD", "EUR"]
    idempotency_key: uuid.UUID


class TipSetting(StrictModel):
    enabled: bool


class SimulationInput(StrictModel):
    status: Literal["PAID", "FAILED", "CANCELLED", "REFUNDED"]


class VerifiedEvent(StrictModel):
    event_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9:_-]+$")
    order_id: uuid.UUID
    transaction_id: str = Field(min_length=1, max_length=128)
    amount_minor: int = Field(strict=True, ge=1, le=100000)
    currency: Literal["CNY", "USD", "EUR"]
    status: PaymentStatus
