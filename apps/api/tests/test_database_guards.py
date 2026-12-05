import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE users SET status='disabled' WHERE id=:owner",
        "DELETE FROM users WHERE id=:owner",
        "UPDATE users SET email='replacement@example.edu' WHERE id=:owner",
        "DELETE FROM system_identity",
        "UPDATE system_identity SET owner_user_id=:other",
        "INSERT INTO system_identity (id, owner_user_id) VALUES (2, :other)",
        "INSERT INTO user_roles (user_id, role_code) VALUES (:other, 'OWNER')",
        "INSERT INTO user_permissions (user_id, permission_code, allowed) "
        "VALUES (:owner, 'document.view', false)",
        "INSERT INTO role_permissions (role_code, permission_code) VALUES ('ADMIN', 'role.manage')",
        "UPDATE roles SET code='OLD_OWNER' WHERE code='OWNER'",
        "DELETE FROM roles WHERE code='OWNER'",
        "DELETE FROM audit_logs",
        "UPDATE audit_logs SET action='tampered'",
        "TRUNCATE audit_logs",
    ],
)
def test_database_rejects_owner_and_audit_mutation(db, accounts, sql):
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text(sql), {"owner": accounts["owner"].id, "other": accounts["other"].id})


def test_runtime_role_cannot_write_system_identity_or_delete_audit(db, accounts):
    for sql in ["DELETE FROM system_identity", "DELETE FROM audit_logs", "DELETE FROM users"]:
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("SET LOCAL ROLE campus_app"))
            db.execute(text(sql))


def test_runtime_role_can_read_and_update_ordinary_user(db, accounts):
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE campus_app"))
        assert db.execute(text("SELECT count(*) FROM users")).scalar() == 4
        db.execute(
            text("UPDATE users SET display_name='changed' WHERE id=:id"),
            {"id": accounts["student"].id},
        )
        db.execute(text("RESET ROLE"))
