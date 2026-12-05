from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import AuditLog, AuthSession, User
from app.security import COOKIE_NAME, token_digest
from tests.conftest import PASSWORD, login


def test_register_login_profile_logout(client, db):
    data = {"email": "New@Example.edu", "password": PASSWORD, "display_name": "新同学"}
    assert client.post("/api/v1/auth/register", json=data).status_code == 201
    response = client.post(
        "/api/v1/auth/login", json={"email": data["email"], "password": PASSWORD}
    )
    assert response.status_code == 200
    auth = response.json()
    assert auth["user"]["roles"] == ["USER"]
    assert "document.upload" not in auth["user"]["permissions"]
    assert "password_hash" not in auth["user"]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    token = client.cookies[COOKIE_NAME]
    assert db.scalar(select(AuthSession).where(AuthSession.token_hash == token_digest(token)))
    client.headers["X-CSRF-Token"] = auth["csrf_token"]
    assert (
        client.patch("/api/v1/users/me", json={"display_name": "修改后的名称"}).status_code == 200
    )
    assert client.get("/api/v1/auth/me").json()["user"]["display_name"] == "修改后的名称"
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.set(COOKIE_NAME, token)
    assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize(
    "extra",
    [
        {"roles": ["OWNER"]},
        {"status": "active"},
        {"permissions": ["system.manage"]},
        {"is_owner": True},
    ],
)
def test_registration_rejects_privilege_fields(client, extra):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new@example.edu",
            "password": PASSWORD,
            "display_name": "new",
            **extra,
        },
    )
    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_email_case_normalization_and_duplicate(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "STUDENT@example.edu",
            "password": PASSWORD,
            "display_name": "duplicate",
        },
    )
    assert response.status_code == 409


def test_bad_password_and_unknown_email_have_same_error(client):
    first = client.post(
        "/api/v1/auth/login", json={"email": "student@example.edu", "password": "wrong"}
    )
    second = client.post(
        "/api/v1/auth/login", json={"email": "missing@example.edu", "password": "wrong"}
    )
    assert first.status_code == second.status_code == 401
    assert first.json() == second.json()


def test_csrf_and_origin_required(client):
    login(client, "student")
    client.headers.pop("X-CSRF-Token")
    assert client.patch("/api/v1/users/me", json={"display_name": "bad"}).status_code == 403
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert (
        client.post(
            "/api/v1/auth/login",
            headers={"Origin": "https://attacker.example"},
            json={"email": "student@example.edu", "password": PASSWORD},
        ).status_code
        == 403
    )


def test_expired_session(client, db):
    login(client, "student")
    session = db.scalar(select(AuthSession))
    session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_rotates_session(client):
    login(client, "student")
    old_token = client.cookies[COOKIE_NAME]
    login(client, "student")
    assert old_token != client.cookies[COOKIE_NAME]
    client.cookies.set(COOKIE_NAME, old_token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_private_profile_cannot_modify_other_user_or_role(client, accounts):
    login(client, "student")
    assert (
        client.patch("/api/v1/users/me", json={"display_name": "X", "roles": ["ADMIN"]}).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/users/{accounts['other'].id}", json={"display_name": "X"}
        ).status_code
        == 404
    )


def test_disabled_user_cannot_login(client, db, accounts):
    accounts["student"].status = "disabled"
    db.commit()
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": "student@example.edu", "password": PASSWORD}
        ).status_code
        == 401
    )


def test_validation_and_audit_do_not_echo_password(client, db):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "bad",
            "password": "sensitive-password",
            "display_name": "x",
        },
    )
    assert response.status_code == 422 and "sensitive-password" not in response.text
    login(client)
    for log in db.scalars(select(AuditLog)):
        assert PASSWORD not in str(log.details)
        assert "password_hash" not in str(log.details)


def test_password_is_argon2id(client, db):
    assert db.scalar(select(User.password_hash)).startswith("$argon2id$")


def test_response_never_cached(client):
    login(client)
    response = client.get("/api/v1/auth/me")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]
