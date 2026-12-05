import hashlib
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.documents.models import Document
from app.documents.service import now, public_documents
from app.models import User
from app.tips.models import PaymentEvent, TipOrder, TipPreference
from app.tips.providers import TRANSITIONS, PaymentProvider
from app.tips.schemas import TipInput, VerifiedEvent


def describe(order: TipOrder) -> dict[str, Any]:
    return {
        "id": str(order.id),
        "payer_id": str(order.payer_id),
        "recipient_id": str(order.recipient_id),
        "resource_id": str(order.resource_id),
        "amount_minor": order.amount_minor,
        "currency": order.currency,
        "provider": order.provider,
        "provider_transaction_id": order.provider_transaction_id,
        "status": order.status,
        "created_at": order.created_at,
        "completed_at": order.completed_at,
        "sandbox": order.provider == "sandbox",
    }


class TipService:
    def create(
        self,
        db: Session,
        payer_id: uuid.UUID,
        data: TipInput,
        provider: PaymentProvider,
        request_id: str,
    ) -> TipOrder:
        previous = db.scalar(
            select(TipOrder).where(
                TipOrder.payer_id == payer_id, TipOrder.idempotency_key == data.idempotency_key
            )
        )
        if previous:
            if (previous.resource_id, previous.amount_minor, previous.currency) != (
                data.resource_id,
                data.amount_minor,
                data.currency,
            ):
                raise HTTPException(409, "幂等标识已用于不同订单")
            return previous
        doc = db.scalar(public_documents(db).where(Document.id == data.resource_id))
        if not doc:
            raise HTTPException(404, "资料不存在或不可见")
        preference = db.get(TipPreference, doc.uploader_id)
        recipient = db.get(User, doc.uploader_id)
        if (
            not preference
            or not preference.enabled
            or not recipient
            or recipient.status != "active"
        ):
            raise HTTPException(409, "贡献者未开启打赏")
        if payer_id == doc.uploader_id:
            raise HTTPException(422, "不能打赏自己的资料")
        order = TipOrder(
            payer_id=payer_id,
            recipient_id=doc.uploader_id,
            resource_id=doc.id,
            amount_minor=data.amount_minor,
            currency=data.currency,
            provider=provider.code,
            idempotency_key=data.idempotency_key,
            status="CREATED",
        )
        db.add(order)
        db.flush()
        order.provider_transaction_id = provider.create_checkout(order)
        record_audit(
            db,
            payer_id,
            "tip.created",
            str(order.id),
            request_id,
            {
                "provider": provider.code,
                "amount_minor": order.amount_minor,
                "currency": order.currency,
            },
        )
        self.apply(db, provider.code, provider.query(order), request_id, payer_id)
        return order

    def apply(
        self,
        db: Session,
        provider: str,
        event: VerifiedEvent,
        request_id: str,
        actor_id: uuid.UUID | None = None,
    ) -> TipOrder:
        order = db.get(TipOrder, event.order_id, with_for_update=True)
        if not order:
            raise HTTPException(404, "订单不存在")
        if (order.provider, order.provider_transaction_id, order.amount_minor, order.currency) != (
            provider,
            event.transaction_id,
            event.amount_minor,
            event.currency,
        ):
            raise HTTPException(409, "支付回调与订单不匹配")
        digest = hashlib.sha256(event.model_dump_json().encode()).hexdigest()
        # ON CONFLICT also serializes callbacks across different orders sharing an event id.
        inserted = db.scalar(
            insert(PaymentEvent)
            .values(
                provider=provider, event_id=event.event_id, order_id=order.id, payload_hash=digest
            )
            .on_conflict_do_nothing()
            .returning(PaymentEvent.event_id)
        )
        if not inserted:
            previous = db.get(PaymentEvent, (provider, event.event_id))
            if not previous or previous.payload_hash != digest:
                raise HTTPException(409, "支付事件标识冲突")
            return order
        before = order.status
        if event.status != before:
            if event.status in TRANSITIONS[before]:
                order.status = event.status
                if event.status in {"PAID", "FAILED", "CANCELLED", "REFUNDED"}:
                    order.completed_at = now()
            elif event.status not in {"CREATED", "PENDING"} and not (
                before == "REFUNDED" and event.status == "PAID"
            ):
                raise HTTPException(409, "支付状态冲突，请查询服务商状态")
            # A late CREATED/PENDING/PAID notification never reverses a later terminal state.
        record_audit(
            db,
            actor_id,
            "tip.payment_event",
            str(order.id),
            request_id,
            {
                "provider": provider,
                "event_id": event.event_id,
                "before": before,
                "after": order.status,
            },
        )
        db.flush()
        return order


service = TipService()
