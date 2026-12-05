import time
import uuid
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException, Query, Request
from redis.exceptions import RedisError
from sqlalchemy import select

from app.audit import record_audit
from app.dependencies import DB, RATE_SCRIPT, Auth, Config, RedisDep
from app.documents.models import Document
from app.documents.service import public_documents
from app.models import User
from app.permissions import require_permission
from app.tips.models import TipOrder, TipPreference
from app.tips.providers import SandboxProvider, get_provider
from app.tips.schemas import SimulationInput, TipInput, TipSetting
from app.tips.service import describe, service

router = APIRouter(prefix="/api/v1", tags=["voluntary tips"])


def throttle(redis: RedisDep, identity: str) -> None:
    try:
        if int(cast(str, redis.eval(RATE_SCRIPT, 1, f"tips:{identity}", 60))) > 30:
            raise HTTPException(429, "打赏请求过于频繁，请稍后再试")
    except RedisError:
        raise HTTPException(503, "支付限流暂时不可用") from None


def own_order(db: DB, auth: Auth, order_id: uuid.UUID, *, payer_only: bool = False) -> TipOrder:
    order = db.get(TipOrder, order_id, with_for_update=True)
    if not order or auth.user.id not in (
        {order.payer_id} if payer_only else {order.payer_id, order.recipient_id}
    ):
        raise HTTPException(404, "订单不存在")
    return order


@router.get("/documents/{doc_id}/tips")
def availability(doc_id: uuid.UUID, db: DB, settings: Config) -> dict[str, Any]:
    doc = db.scalar(public_documents(db).where(Document.id == doc_id))
    if not doc:
        raise HTTPException(404, "资料不存在或不可见")
    preference = db.get(TipPreference, doc.uploader_id)
    recipient = db.get(User, doc.uploader_id)
    return {
        "enabled": bool(
            preference and preference.enabled and recipient and recipient.status == "active"
        ),
        "provider": settings.payment_provider,
        "sandbox": settings.payment_provider == "sandbox",
    }


@router.get("/users/me/tip-settings")
def preference(auth: Auth, db: DB) -> dict[str, bool]:
    row = db.get(TipPreference, auth.user.id)
    return {"enabled": bool(row and row.enabled)}


@router.put("/users/me/tip-settings")
def update_preference(data: TipSetting, auth: Auth, db: DB, request: Request) -> dict[str, bool]:
    row = db.get(TipPreference, auth.user.id)
    if not row:
        row = TipPreference(user_id=auth.user.id)
        db.add(row)
    row.enabled = data.enabled
    record_audit(
        db,
        auth.user.id,
        "tip.preference",
        str(auth.user.id),
        request.state.request_id,
        {"enabled": data.enabled},
    )
    return {"enabled": data.enabled}


@router.post("/tips/orders", status_code=201)
def create(
    data: TipInput, auth: Auth, db: DB, settings: Config, redis: RedisDep, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    throttle(redis, str(auth.user.id))
    return describe(
        service.create(db, auth.user.id, data, get_provider(db, settings), request.state.request_id)
    )


@router.get("/tips/orders")
def orders(
    auth: Auth,
    db: DB,
    direction: Literal["sent", "received"] = "sent",
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    column = TipOrder.payer_id if direction == "sent" else TipOrder.recipient_id
    rows = db.scalars(
        select(TipOrder)
        .where(column == auth.user.id)
        .order_by(TipOrder.created_at.desc(), TipOrder.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {"items": [describe(r) for r in rows[:limit]], "has_more": len(rows) > limit}


@router.get("/tips/orders/{order_id}")
def detail(order_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    return describe(own_order(db, auth, order_id))


@router.post("/tips/orders/{order_id}/refresh")
def refresh(
    order_id: uuid.UUID, auth: Auth, db: DB, settings: Config, redis: RedisDep, request: Request
) -> dict[str, Any]:
    throttle(redis, str(auth.user.id))
    order = own_order(db, auth, order_id)
    provider = get_provider(db, settings)
    return describe(
        service.apply(
            db, provider.code, provider.query(order), request.state.request_id, auth.user.id
        )
    )


@router.post("/tips/orders/{order_id}/sandbox")
def simulate(
    order_id: uuid.UUID,
    data: SimulationInput,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    request: Request,
) -> dict[str, Any]:
    throttle(redis, str(auth.user.id))
    order = own_order(db, auth, order_id, payer_only=True)
    provider = get_provider(db, settings)
    if not isinstance(provider, SandboxProvider):
        raise HTTPException(404, "模拟支付未启用")
    # Only this explicit non-production sandbox route can alter the fake provider ledger.
    event = provider.simulate(order, data.status)
    body, timestamp = event.model_dump_json().encode(), str(int(time.time()))
    verified = provider.verify_webhook(body, timestamp, provider.sign(body, timestamp))
    record_audit(
        db,
        auth.user.id,
        "tip.sandbox_simulation",
        str(order.id),
        request.state.request_id,
        {"status": data.status},
    )
    return describe(
        service.apply(db, provider.code, verified, request.state.request_id, auth.user.id)
    )


@router.post("/payments/webhooks/sandbox")
async def webhook(request: Request, db: DB, settings: Config) -> dict[str, str]:
    provider = get_provider(db, settings)
    raw = bytearray()
    async for part in request.stream():
        raw.extend(part)
        if len(raw) > 16384:
            raise HTTPException(413, "回调内容过大")
    event = provider.verify_webhook(
        bytes(raw),
        request.headers.get("x-payment-timestamp", ""),
        request.headers.get("x-payment-signature", ""),
    )
    service.apply(db, provider.code, event, request.state.request_id)
    return {"status": "accepted"}


@router.get("/admin/tips/orders")
def admin_orders(
    auth: Auth,
    db: DB,
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "tip.manage")
    stmt = select(TipOrder)
    if status:
        stmt = stmt.where(TipOrder.status == status)
    rows = db.scalars(
        stmt.order_by(TipOrder.created_at.desc(), TipOrder.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {"items": [describe(r) for r in rows[:limit]], "has_more": len(rows) > limit}


@router.post("/admin/tips/orders/{order_id}/refresh")
def admin_refresh(
    order_id: uuid.UUID, auth: Auth, db: DB, settings: Config, redis: RedisDep, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "tip.manage")
    throttle(redis, str(auth.user.id))
    order = db.get(TipOrder, order_id, with_for_update=True)
    if not order:
        raise HTTPException(404, "订单不存在")
    provider = get_provider(db, settings)
    return describe(
        service.apply(
            db, provider.code, provider.query(order), request.state.request_id, auth.user.id
        )
    )
