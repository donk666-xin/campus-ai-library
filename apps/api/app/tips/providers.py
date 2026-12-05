"""Provider boundary. No business route trusts a browser's payment-success claim."""

import hashlib
import hmac
import time
from typing import Protocol

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.tips.models import SandboxPayment, TipOrder
from app.tips.schemas import VerifiedEvent

TRANSITIONS = {
    "CREATED": {"PENDING", "FAILED", "CANCELLED"},
    "PENDING": {"PAID", "FAILED", "CANCELLED"},
    "PAID": {"REFUNDED"},
    "FAILED": set(),
    "CANCELLED": set(),
    "REFUNDED": set(),
}


class PaymentProvider(Protocol):
    code: str

    def create_checkout(self, order: TipOrder) -> str: ...
    def verify_webhook(self, body: bytes, timestamp: str, signature: str) -> VerifiedEvent: ...
    def query(self, order: TipOrder) -> VerifiedEvent: ...


class SandboxProvider:
    code = "sandbox"

    def __init__(self, db: Session, secret: str):
        self.db, self.secret = db, secret

    def create_checkout(self, order: TipOrder) -> str:
        self.db.add(SandboxPayment(order_id=order.id, status="PENDING"))
        self.db.flush()
        return f"sandbox_{order.id}"

    def sign(self, body: bytes, timestamp: str) -> str:
        return hmac.new(
            self.secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
        ).hexdigest()

    def verify_webhook(self, body: bytes, timestamp: str, signature: str) -> VerifiedEvent:
        try:
            if len(timestamp) > 12 or abs(time.time() - int(timestamp)) > 300:
                raise ValueError
            if not hmac.compare_digest(self.sign(body, timestamp), signature):
                raise ValueError
            return VerifiedEvent.model_validate_json(body)
        except (ValueError, TypeError, ValidationError):
            raise HTTPException(400, "支付回调校验失败") from None

    def query(self, order: TipOrder) -> VerifiedEvent:
        ledger = self.db.get(SandboxPayment, order.id)
        if not ledger:
            raise HTTPException(409, "模拟支付记录不存在")
        return VerifiedEvent.model_validate(
            {
                "event_id": f"sandbox:{order.id}:{ledger.revision}",
                "order_id": order.id,
                "transaction_id": order.provider_transaction_id,
                "amount_minor": order.amount_minor,
                "currency": order.currency,
                "status": ledger.status,
            }
        )

    def simulate(self, order: TipOrder, target: str) -> VerifiedEvent:
        ledger = self.db.get(SandboxPayment, order.id, with_for_update=True)
        if not ledger:
            raise HTTPException(409, "模拟支付记录不存在")
        if target != ledger.status:
            if target not in TRANSITIONS[ledger.status]:
                raise HTTPException(409, "模拟支付状态不可这样转换")
            ledger.status, ledger.revision = target, ledger.revision + 1
            self.db.flush()
        return self.query(order)


def get_provider(db: Session, settings: Settings) -> PaymentProvider:
    if settings.payment_provider != "sandbox" or settings.environment == "production":
        raise HTTPException(503, "尚未启用支付；资料阅读、搜索和下载始终免费")
    return SandboxProvider(db, settings.payment_webhook_secret.get_secret_value())
