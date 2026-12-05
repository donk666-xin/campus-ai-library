import pytest
from sqlalchemy import select

from app.bootstrap import create_owner
from app.models import AuditLog, RolePermission, UserPermission
from app.permissions import PERMISSIONS, effective_permissions
from app.schemas import RegisterInput
from tests.conftest import PASSWORD, login


@pytest.mark.parametrize(
    "path", ["/admin/users", "/admin/roles", "/admin/permissions", "/admin/audit"]
)
def test_anonymous_and_user_cannot_access_admin(client, path):
    assert client.get(f"/api/v1{path}").status_code == 401
    login(client, "student")
    assert client.get(f"/api/v1{path}").status_code == 403


def test_owner_has_all_permissions(client):
    result = login(client)
    assert result["user"]["roles"] == ["OWNER"]
    assert set(result["user"]["permissions"]) == set(PERMISSIONS)


def test_owner_grants_and_revokes_upload_with_audit(client, db, accounts):
    login(client)
    path = f"/api/v1/admin/users/{accounts['student'].id}/upload-permission"
    granted = client.put(path, json={"allowed": True})
    assert granted.status_code == 200
    assert "document.upload" in granted.json()["permissions"]
    assert client.put(path, json={"allowed": False}).status_code == 200
    assert "document.upload" not in effective_permissions(db, accounts["student"].id)
    logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "user.permission.update")))
    assert len(logs) == 2
    assert logs[0].details == {"permission": "document.upload", "before": None, "after": True}
    assert logs[1].details["after"] is False


def test_explicit_deny_overrides_role_and_null_restores_inheritance(client, db, accounts):
    login(client)
    db.add(RolePermission(role_code="USER", permission_code="document.upload"))
    db.commit()
    path = f"/api/v1/admin/users/{accounts['student'].id}/permissions/document.upload"
    assert client.put(path, json={"allowed": False}).status_code == 200
    assert "document.upload" not in effective_permissions(db, accounts["student"].id)
    response = client.put(path, json={"allowed": None})
    assert "document.upload" in response.json()["permissions"]


@pytest.mark.parametrize("who", ["student", "admin"])
@pytest.mark.parametrize(
    "suffix,body",
    [
        ("roles", {"roles": ["ADMIN"]}),
        ("upload-permission", {"allowed": True}),
        ("permissions/user.manage", {"allowed": True}),
    ],
)
def test_nonowner_cannot_escalate(client, accounts, who, suffix, body):
    login(client, who)
    assert (
        client.put(f"/api/v1/admin/users/{accounts[who].id}/{suffix}", json=body).status_code == 403
    )


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_owner_cannot_be_disabled_demoted_or_overridden(client, accounts, who):
    login(client, who)
    root = f"/api/v1/admin/users/{accounts['owner'].id}"
    assert client.patch(root + "/status", json={"status": "disabled"}).status_code == 403
    assert client.put(root + "/roles", json={"roles": ["USER"]}).status_code == 403
    assert (
        client.put(root + "/permissions/document.view", json={"allowed": False}).status_code == 403
    )
    assert client.delete(root).status_code in {404, 405}


def test_no_api_can_assign_owner_or_change_owner_role(client, accounts):
    login(client)
    assert (
        client.put(
            f"/api/v1/admin/users/{accounts['student'].id}/roles", json={"roles": ["OWNER"]}
        ).status_code
        == 422
    )
    assert (
        client.put("/api/v1/admin/roles/OWNER/permissions", json={"permissions": []}).status_code
        == 403
    )
    assert (
        client.post("/api/v1/owner", json={"user_id": str(accounts["student"].id)}).status_code
        == 404
    )


def test_second_bootstrap_rejected(db, accounts):
    with pytest.raises(ValueError, match="第二 OWNER"):
        create_owner(
            db, RegisterInput(email="second@example.edu", password=PASSWORD, display_name="x")
        )


def test_admin_can_manage_student_but_not_self_or_owner(client, accounts):
    login(client, "admin")
    root = "/api/v1/admin/users/"
    assert (
        client.patch(
            root + str(accounts["student"].id) + "/status", json={"status": "disabled"}
        ).status_code
        == 200
    )
    assert (
        client.patch(
            root + str(accounts["admin"].id) + "/status", json={"status": "disabled"}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            root + str(accounts["owner"].id) + "/status", json={"status": "disabled"}
        ).status_code
        == 403
    )


def test_role_not_enough_permission_override_removes_admin_access(client, db, accounts):
    db.add(UserPermission(user_id=accounts["admin"].id, permission_code="user.view", allowed=False))
    db.commit()
    login(client, "admin")
    assert client.get("/api/v1/admin/users").status_code == 403
    assert client.get("/api/v1/admin/audit").status_code == 200


def test_user_can_be_delegated_read_permission_without_admin_role(client, db, accounts):
    db.add(
        UserPermission(user_id=accounts["student"].id, permission_code="user.view", allowed=True)
    )
    db.commit()
    login(client, "student")
    assert client.get("/api/v1/admin/users").status_code == 200
    assert client.get("/api/v1/admin/audit").status_code == 403


def test_role_permission_change_is_immediate(client, accounts):
    login(client, "admin")
    old_token = client.cookies.get("campus_session")
    client.cookies.clear()
    login(client)
    response = client.put(
        "/api/v1/admin/roles/ADMIN/permissions", json={"permissions": ["document.view"]}
    )
    assert response.status_code == 200
    # Reuse the original ADMIN session, without logging in again.
    client.cookies.clear()
    client.cookies.set("campus_session", old_token)
    assert client.get("/api/v1/admin/users").status_code == 403
    assert old_token


def test_permission_mutation_rolls_back_when_audit_write_fails(client, db, accounts, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    login(client)

    def failed_audit(*args, **kwargs):
        raise SQLAlchemyError("synthetic audit failure")

    monkeypatch.setattr("app.api.record_audit", failed_audit)
    response = client.put(
        f"/api/v1/admin/users/{accounts['student'].id}/upload-permission",
        json={"allowed": True},
    )
    assert response.status_code == 503
    assert "document.upload" not in effective_permissions(db, accounts["student"].id)


@pytest.mark.parametrize(
    "permission",
    ["role.manage", "permission.manage", "user.grant_upload", "system.manage", "unknown"],
)
def test_control_plane_permissions_not_delegable(client, accounts, permission):
    login(client)
    assert (
        client.put(
            "/api/v1/admin/roles/ADMIN/permissions", json={"permissions": [permission]}
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/admin/users/{accounts['student'].id}/permissions/{permission}",
            json={"allowed": True},
        ).status_code
        == 422
    )


def test_pagination_and_search(client):
    login(client)
    result = client.get("/api/v1/admin/users?q=student&limit=1").json()
    assert result["total"] == 1 and result["items"][0]["email"] == "student@example.edu"
    assert client.get("/api/v1/admin/users?limit=100000").status_code == 422
