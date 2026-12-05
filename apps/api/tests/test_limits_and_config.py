from unittest.mock import patch

import pytest
from pydantic import ValidationError
from redis.exceptions import ConnectionError

from app.config import Settings, get_settings
from tests.conftest import PASSWORD, login


def test_redis_rate_limit(client):
    settings = get_settings()
    original = settings.auth_account_limit
    settings.auth_account_limit = 2
    try:
        payload = {"email": "unknown@example.edu", "password": PASSWORD}
        assert client.post("/api/v1/auth/login", json=payload).status_code == 401
        assert client.post("/api/v1/auth/login", json=payload).status_code == 401
        assert client.post("/api/v1/auth/login", json=payload).status_code == 429
    finally:
        settings.auth_account_limit = original


def test_redis_outage_fails_auth_closed(client, fake_redis):
    with patch.object(fake_redis, "eval", side_effect=ConnectionError("private connection data")):
        response = client.post(
            "/api/v1/auth/login", json={"email": "owner@example.edu", "password": PASSWORD}
        )
    assert response.status_code == 503
    assert "private connection data" not in response.text


def test_health_reports_dependencies(client, fake_redis):
    assert client.get("/api/v1/health/live").status_code == 200
    assert client.get("/api/v1/health/ready").status_code == 200
    with patch.object(fake_redis, "ping", side_effect=ConnectionError()):
        assert client.get("/api/v1/health/ready").status_code == 503


def test_registration_switch(client):
    settings = get_settings()
    settings.registration_enabled = False
    try:
        assert client.get("/api/v1/site").json()["registration_enabled"] is False
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": "new@example.edu", "password": PASSWORD, "display_name": "X"},
            ).status_code
            == 403
        )
    finally:
        settings.registration_enabled = True


def test_production_requires_secure_cookie_and_https():
    with pytest.raises(ValidationError):
        Settings(environment="production", cookie_secure=False)
    with pytest.raises(ValidationError):
        Settings(environment="production", cookie_secure=True, public_origin="http://example.edu")
    assert Settings(
        environment="production", cookie_secure=True, public_origin="https://library.example.edu"
    ).cookie_secure


def test_weak_secret_rejected():
    with pytest.raises(ValidationError):
        Settings(secret_key="short")


def test_secure_cookie_when_configured(client):
    settings = get_settings()
    settings.cookie_secure = True
    try:
        response = client.post(
            "/api/v1/auth/login", json={"email": "owner@example.edu", "password": PASSWORD}
        )
        assert "; Secure" in response.headers["set-cookie"]
    finally:
        settings.cookie_secure = False


def test_status_disable_revokes_all_sessions(client, db, accounts):
    from sqlalchemy import func, select

    from app.models import AuthSession

    login(client, "student")
    student_token = client.cookies.get("campus_session")
    client.cookies.clear()
    login(client)
    assert (
        client.patch(
            f"/api/v1/admin/users/{accounts['student'].id}/status", json={"status": "disabled"}
        ).status_code
        == 200
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuthSession)
            .where(AuthSession.user_id == accounts["student"].id)
        )
        == 0
    )
    client.cookies.clear()
    client.cookies.set("campus_session", student_token)
    assert client.get("/api/v1/auth/me").status_code == 401
