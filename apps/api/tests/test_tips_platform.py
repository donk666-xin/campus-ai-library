import base64
import hashlib
import hmac
import io
import json
import time
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.models import AuditLog
from app.tips.models import PaymentEvent, TipOrder
from tests.conftest import login
from tests.test_search_stars import catalog as catalog_fixture
from tests.test_search_stars import document

catalog = catalog_fixture
WEBHOOK_SECRET = "test-only-webhook-secret-independent-123456789"


@pytest.fixture
def payments(client, db, catalog, monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", WEBHOOK_SECRET)
    get_settings.cache_clear()
    doc, _ = document(db, catalog, body="免费资料不会被打赏解锁")
    login(client)
    assert client.put("/api/v1/users/me/tip-settings", json={"enabled": True}).status_code == 200
    client.post("/api/v1/auth/logout")
    login(client, "student")
    yield doc
    get_settings.cache_clear()


def create(client, doc, **changes):
    return client.post(
        "/api/v1/tips/orders",
        json={
            "resource_id": str(doc.id),
            "amount_minor": 500,
            "currency": "CNY",
            "idempotency_key": str(uuid.uuid4()),
            **changes,
        },
    )


def event(order, **changes):
    return {
        "event_id": str(uuid.uuid4()),
        "order_id": order["id"],
        "transaction_id": order["provider_transaction_id"],
        "amount_minor": order["amount_minor"],
        "currency": order["currency"],
        "status": "PAID",
        **changes,
    }


def callback(client, payload, *, timestamp=None, secret=WEBHOOK_SECRET):
    body = json.dumps(payload).encode()
    timestamp = str(timestamp if timestamp is not None else int(time.time()))
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    # Real callbacks do not have Origin, cookies or CSRF. Only the signed exact route is exempt.
    return client.post(
        "/api/v1/payments/webhooks/sandbox",
        content=body,
        headers={
            "Origin": "https://provider.invalid",
            "x-payment-timestamp": timestamp,
            "x-payment-signature": signature,
            "Content-Type": "application/json",
        },
    )


def test_order_idempotency_and_free_star_independence(client, db, payments):
    key = str(uuid.uuid4())
    response = create(client, payments, idempotency_key=key)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PENDING" and order["sandbox"]
    for _ in range(3):
        assert create(client, payments, idempotency_key=key).json()["id"] == order["id"]
    assert create(client, payments, idempotency_key=key, amount_minor=501).status_code == 409
    assert db.scalar(select(func.count()).select_from(TipOrder)) == 1
    assert client.get(f"/api/v1/documents/{payments.id}/star").json()["star_count"] == 0
    assert callback(client, event(order)).status_code == 200
    assert client.get(f"/api/v1/tips/orders/{order['id']}").json()["status"] == "PAID"
    assert client.get(f"/api/v1/documents/{payments.id}/star").json()["star_count"] == 0
    assert client.put(f"/api/v1/documents/{payments.id}/star").status_code == 200
    assert client.get("/api/v1/search?q=免费资料").json()["items"]


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_minor": 0},
        {"amount_minor": -1},
        {"amount_minor": 1.5},
        {"amount_minor": True},
        {"amount_minor": "500"},
        {"amount_minor": 100001},
        {"currency": "XXX"},
        {"status": "PAID"},
        {"recipient_id": str(uuid.uuid4())},
        {"provider": "real"},
    ],
)
def test_payment_input_not_trusted(client, payments, changes):
    assert create(client, payments, **changes).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_minor": 501},
        {"currency": "USD"},
        {"transaction_id": "forged"},
    ],
)
def test_amount_currency_transaction_verification(client, payments, changes):
    order = create(client, payments).json()
    assert callback(client, event(order, **changes)).status_code == 409
    assert client.get(f"/api/v1/tips/orders/{order['id']}").json()["status"] == "PENDING"


def test_signature_replay_duplicate_collision_and_terminal_status(client, db, payments):
    order = create(client, payments).json()
    paid = event(order)
    assert callback(client, paid, secret="wrong-key").status_code == 400
    assert callback(client, paid, timestamp=int(time.time()) - 600).status_code == 400
    assert callback(client, paid, timestamp=int(time.time()) + 600).status_code == 400
    for _ in range(4):
        assert callback(client, paid).status_code == 200
    assert (
        db.scalar(
            select(func.count())
            .select_from(PaymentEvent)
            .where(PaymentEvent.event_id == paid["event_id"])
        )
        == 1
    )
    assert callback(client, {**paid, "status": "REFUNDED"}).status_code == 409
    assert callback(client, event(order, status="REFUNDED")).status_code == 200
    assert callback(client, event(order, status="PENDING")).status_code == 200
    assert callback(client, event(order, status="PAID")).status_code == 200
    assert client.get(f"/api/v1/tips/orders/{order['id']}").json()["status"] == "REFUNDED"
    assert client.post("/api/v1/payments/webhooks/sandbox", content=b"x" * 16385).status_code == 413
    assert (
        client.post(
            "/api/v1/payments/webhooks/sandbox",
            content=b"{}",
            headers={"Origin": "https://untrusted.invalid"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/tips/orders", json={}, headers={"Origin": "https://untrusted.invalid"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("outcome", ["PAID", "FAILED", "CANCELLED"])
def test_sandbox_query_transitions_and_refund(client, payments, outcome):
    order = create(client, payments).json()
    base = f"/api/v1/tips/orders/{order['id']}"
    response = client.post(base + "/sandbox", json={"status": outcome})
    assert response.status_code == 200 and response.json()["status"] == outcome
    assert client.post(base + "/refresh").json()["status"] == outcome
    if outcome == "PAID":
        assert (
            client.post(base + "/sandbox", json={"status": "REFUNDED"}).json()["status"]
            == "REFUNDED"
        )
    else:
        assert client.post(base + "/sandbox", json={"status": "PAID"}).status_code == 409


def test_order_isolation_preferences_and_unpublished(client, payments, db):
    order = create(client, payments).json()
    client.post("/api/v1/auth/logout")
    login(client, "other")
    assert client.get(f"/api/v1/tips/orders/{order['id']}").status_code == 404
    assert (
        client.post(
            f"/api/v1/tips/orders/{order['id']}/sandbox", json={"status": "PAID"}
        ).status_code
        == 404
    )
    assert client.get("/api/v1/tips/orders").json()["items"] == []
    assert client.get("/api/v1/admin/tips/orders").status_code == 403
    client.post("/api/v1/auth/logout")
    login(client)
    assert (
        client.get("/api/v1/tips/orders?direction=received").json()["items"][0]["id"] == order["id"]
    )
    assert client.get("/api/v1/admin/tips/orders").status_code == 200
    assert create(client, payments).status_code == 422  # Cannot tip oneself.
    client.put("/api/v1/users/me/tip-settings", json={"enabled": False})
    client.post("/api/v1/auth/logout")
    login(client, "student")
    assert create(client, payments).status_code == 409
    assert client.get(f"/api/v1/tips/orders/{order['id']}").status_code == 200
    payments.status = "REJECTED"
    db.commit()
    assert create(client, payments).status_code == 404


def test_payment_audit_failure_rolls_back(client, payments, db, monkeypatch):
    order = create(client, payments).json()

    def fail(*args, **kwargs):
        raise SQLAlchemyError("private-provider-error")

    monkeypatch.setattr("app.tips.service.record_audit", fail)
    response = callback(client, event(order))
    assert response.status_code == 503 and "private-provider-error" not in response.text
    db.expire_all()
    assert db.get(TipOrder, uuid.UUID(order["id"])).status == "PENDING"


def test_sandbox_disabled_and_forbidden_in_production(client, payments, monkeypatch):
    values = get_settings().model_dump()
    values.update(
        environment="production", public_origin="https://campus.example.edu", cookie_secure=True
    )
    with pytest.raises(ValidationError):
        Settings(**values)
    monkeypatch.setenv("PAYMENT_PROVIDER", "disabled")
    get_settings.cache_clear()
    assert create(client, payments).status_code == 503
    assert client.get(f"/api/v1/documents/{payments.id}").status_code == 200


def test_payment_csrf_rate_limit(client, payments, fake_redis):
    csrf = client.headers.pop("X-CSRF-Token")
    assert create(client, payments).status_code == 403
    client.headers["X-CSRF-Token"] = csrf
    user = client.get("/api/v1/auth/me").json()["user"]["id"]
    fake_redis.set(f"tips:{user}", 30, ex=60)
    assert create(client, payments).status_code == 429


def test_site_settings_logo_permissions_and_registration(client, db):
    login(client, "admin")
    assert client.get("/api/v1/admin/settings").status_code == 403
    assert client.get("/api/v1/admin/processing-jobs").status_code == 403
    client.post("/api/v1/auth/logout")
    login(client)
    settings = {
        "name": "任意大学资料库",
        "tagline": "共享课程",
        "primary_color": "#123456",
        "registration_enabled": False,
    }
    assert client.put("/api/v1/admin/settings", json=settings).status_code == 200
    public = client.get("/api/v1/site").json()
    assert public["name"] == settings["name"] and public["registration_enabled"] is False
    assert client.get("/api/v1/admin/processing-jobs?limit=101").status_code == 422
    assert (
        client.put(
            "/api/v1/admin/settings", json={**settings, "primary_color": "url(javascript:alert(1))"}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/admin/settings/logo",
            json={"content_base64": base64.b64encode(b"<svg onload=alert(1)></svg>").decode()},
        ).status_code
        == 422
    )
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(buffer, format="JPEG")
    assert (
        client.put(
            "/api/v1/admin/settings/logo",
            json={"content_base64": base64.b64encode(buffer.getvalue()).decode()},
        ).status_code
        == 204
    )
    logo = client.get("/api/v1/site/logo")
    assert logo.headers["content-type"] == "image/png" and logo.content.startswith(b"\x89PNG")
    assert client.delete("/api/v1/admin/settings/logo").status_code == 204
    assert client.get("/api/v1/site/logo").status_code == 404
    client.post("/api/v1/auth/logout")
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": "new@example.edu",
                "display_name": "new",
                "password": "A-test-password-123!",
            },
        ).status_code
        == 403
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "system.settings.update")
        )
        == 1
    )


def test_orders_block_destructive_downgrade(client, db, payments):
    assert create(client, payments).status_code == 201
    migration = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    migration.attributes["connection"] = db.connection()
    with (
        pytest.raises(SQLAlchemyError, match="Refusing to discard V1 orders or settings"),
        db.begin_nested(),
    ):
        command.downgrade(migration, "0008_research")
