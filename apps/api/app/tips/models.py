import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

STATES = "'CREATED','PENDING','PAID','FAILED','CANCELLED','REFUNDED'"


class TipPreference(Base):
    __tablename__ = "tip_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class TipOrder(Base):
    """One voluntary Tip, one immutable amount and one provider order; no entitlement."""

    __tablename__ = "tip_orders"
    __table_args__ = (
        UniqueConstraint("payer_id", "idempotency_key", name="uq_tip_request"),
        UniqueConstraint("provider", "provider_transaction_id", name="uq_tip_transaction"),
        CheckConstraint(f"status IN ({STATES})", name="tip_status"),
        CheckConstraint("amount_minor BETWEEN 1 AND 100000", name="tip_amount"),
        CheckConstraint("currency IN ('CNY','USD','EUR')", name="tip_currency"),
        CheckConstraint("payer_id <> recipient_id", name="tip_not_self"),
        Index("ix_tip_payer_created", "payer_id", "created_at"),
        Index("ix_tip_recipient_created", "recipient_id", "created_at"),
        Index("ix_tip_created", "created_at", "id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    recipient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    resource_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id"), index=True)
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    provider: Mapped[str] = mapped_column(String(32))
    provider_transaction_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[uuid.UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(16), default="CREATED", server_default="CREATED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tip_orders.id"), index=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SandboxPayment(Base):
    """Fake provider ledger, separate from merchant order state. Never represents real funds."""

    __tablename__ = "sandbox_payments"
    __table_args__ = (CheckConstraint(f"status IN ({STATES})", name="sandbox_payment_status"),)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tip_orders.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
