import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.bootstrap import create_owner
from app.models import (
    AuditLog,
    AuthSession,
    RolePermission,
    SystemIdentity,
    User,
    UserPermission,
    UserRole,
)
from app.schemas import RegisterInput
from app.taxonomy.models import CourseMajor, ResourceType, School
from tests.conftest import PASSWORD, TEST_URL, login

ROOT = "/api/v1/admin/taxonomy"
KINDS = ["schools", "colleges", "majors", "courses", "resource-types"]


def create(client, kind, code, **fields):
    response = client.post(f"{ROOT}/{kind}", json={"code": code, "name": code, **fields})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def catalog(client):
    login(client)
    a = create(client, "schools", "A", name="测试甲大学")
    b = create(client, "schools", "B", name="测试乙大学")
    c1 = create(client, "colleges", "C1", school_id=a["id"])
    c2 = create(client, "colleges", "C2", school_id=a["id"])
    c3 = create(client, "colleges", "C1", school_id=b["id"])
    m1 = create(client, "majors", "M1", college_id=c1["id"])
    m2 = create(client, "majors", "M2", college_id=c1["id"])
    m3 = create(client, "majors", "M3", college_id=c2["id"])
    m4 = create(client, "majors", "M1", college_id=c3["id"])
    course = create(
        client, "courses", "COMMON", school_id=a["id"], major_ids=[m1["id"], m2["id"], m3["id"]]
    )
    other = create(client, "courses", "COMMON", school_id=b["id"], major_ids=[m4["id"]])
    return dict(
        a=a, b=b, c1=c1, c2=c2, c3=c3, m1=m1, m2=m2, m3=m3, m4=m4, course=course, other=other
    )


def test_default_types_and_no_hardcoded_school(client):
    assert client.get("/api/v1/schools").json() == {"items": [], "total": 0}
    assert client.get("/api/v1/catalog/settings").json() == {
        "single_school": False,
        "default_school_id": None,
    }
    types = client.get("/api/v1/resource-types").json()
    assert [item["name"] for item in types["items"]] == [
        "教材",
        "课件",
        "笔记",
        "复习资料",
        "往年资料",
        "实验资料",
        "项目/作业参考",
        "论文/文献",
        "其他",
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_every_admin_route_requires_permission(client, kind):
    item_id = str(uuid.uuid4())
    payload = {"name": "test", "code": "test"}
    if kind in {"colleges", "courses"}:
        payload["school_id"] = item_id
    if kind == "majors":
        payload["college_id"] = item_id
    for who, status in [(None, 401), ("student", 403), ("admin", 403)]:
        if who:
            login(client, who)
        assert client.get(f"{ROOT}/{kind}").status_code == status
        assert client.post(f"{ROOT}/{kind}", json=payload).status_code == status
        assert client.patch(f"{ROOT}/{kind}/{item_id}", json={"name": "new"}).status_code == status
        assert client.delete(f"{ROOT}/{kind}/{item_id}").status_code == status
        assert client.put(f"{ROOT}/settings", json={"single_school": False}).status_code == status


@pytest.mark.parametrize("who", ["admin", "student"])
def test_owner_can_delegate_and_revoke_taxonomy_without_role_escalation(client, accounts, who):
    login(client)
    path = f"/api/v1/admin/users/{accounts[who].id}/permissions/taxonomy.manage"
    assert client.put(path, json={"allowed": True}).status_code == 200
    login(client, who)
    row = create(client, "schools", "DELEGATED")
    assert client.get(f"{ROOT}/schools").status_code == 200
    assert client.patch(f"{ROOT}/schools/{row['id']}", json={"name": "changed"}).status_code == 200
    assert client.put(f"{ROOT}/settings", json={"single_school": False}).status_code == 200
    assert client.delete(f"{ROOT}/schools/{row['id']}").status_code == 204
    assert client.put(path, json={"allowed": True}).status_code == 403
    token, csrf = client.cookies.get("campus_session"), client.headers["X-CSRF-Token"]
    client.cookies.clear()
    login(client)
    assert client.put(path, json={"allowed": False}).status_code == 200
    client.cookies.clear()
    client.cookies.set("campus_session", token)
    client.headers["X-CSRF-Token"] = csrf
    assert client.post(f"{ROOT}/schools", json={"name": "x", "code": "X"}).status_code == 403


def test_taxonomy_role_grant_and_explicit_deny(client, db, accounts):
    db.add(RolePermission(role_code="ADMIN", permission_code="taxonomy.manage"))
    db.commit()
    login(client, "admin")
    assert client.get(f"{ROOT}/schools").status_code == 200
    db.add(
        UserPermission(
            user_id=accounts["admin"].id, permission_code="taxonomy.manage", allowed=False
        )
    )
    db.commit()
    assert client.get(f"{ROOT}/schools").status_code == 403


def test_taxonomy_writes_require_csrf(client):
    login(client)
    del client.headers["X-CSRF-Token"]
    assert client.post(f"{ROOT}/schools", json={"name": "x", "code": "X"}).status_code == 403


def test_same_school_shared_courses_filter_without_duplicates(client, catalog):
    course = catalog["course"]
    detail = client.get(f"/api/v1/courses/{course['id']}").json()
    assert len(detail["majors"]) == 3
    assert {m["college_name"] for m in detail["majors"]} == {"C1", "C2"}
    assert (
        client.get(f"/api/v1/colleges/{catalog['c1']['id']}").json()["school_name"] == "测试甲大学"
    )
    for query in [
        f"school_id={catalog['a']['id']}",
        f"college_id={catalog['c1']['id']}",
        f"major_id={catalog['m3']['id']}",
    ]:
        result = client.get(f"/api/v1/courses?{query}&limit=1").json()
        assert result["total"] == 1 and result["items"][0]["id"] == course["id"]
        assert client.get(f"/api/v1/courses?{query}&offset=1").json()["items"] == []
    assert (
        client.get(
            f"/api/v1/courses?college_id={catalog['c1']['id']}&major_id={catalog['m4']['id']}"
        ).json()["total"]
        == 0
    )
    public = create(client, "courses", "PUBLIC", school_id=catalog["a"]["id"])
    assert client.get(f"/api/v1/courses/{public['id']}").json()["majors"] == []


def test_cross_school_and_invalid_relations_roll_back(client, catalog):
    path = f"{ROOT}/courses/{catalog['course']['id']}"
    old = set(catalog["course"]["major_ids"])
    for ids in [[catalog["m4"]["id"]], [str(uuid.uuid4())], [catalog["m1"]["id"]] * 2]:
        assert client.patch(path, json={"name": "bad", "major_ids": ids}).status_code == 422
        assert client.get(f"/api/v1/courses/{catalog['course']['id']}").json()["name"] == "COMMON"
        assert {
            m["id"]
            for m in client.get(f"/api/v1/courses/{catalog['course']['id']}").json()["majors"]
        } == old
    assert (
        client.post(
            f"{ROOT}/courses",
            json={
                "name": "bad",
                "code": "BAD",
                "school_id": catalog["a"]["id"],
                "major_ids": [catalog["m4"]["id"]],
            },
        ).status_code
        == 422
    )
    assert client.get(f"{ROOT}/courses").json()["total"] == 2
    assert client.patch(path, json={"major_ids": [catalog["m2"]["id"]]}).status_code == 200
    assert client.patch(path, json={"major_ids": []}).json()["major_ids"] == []


def test_database_composite_foreign_keys_reject_cross_school(client, catalog, db):
    for sql, params in [
        (
            "INSERT INTO course_majors (course_id,major_id,school_id) "
            "VALUES (:course,:major,:school)",
            {
                "course": catalog["course"]["id"],
                "major": catalog["m4"]["id"],
                "school": catalog["a"]["id"],
            },
        ),
        (
            "UPDATE majors SET school_id=:school WHERE id=:major",
            {"school": catalog["b"]["id"], "major": catalog["m1"]["id"]},
        ),
    ]:
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text(sql), params)


def test_code_scope_normalization_and_update_validation(client, catalog):
    item = create(
        client, "courses", " lower-code ", name="  标准名称  ", school_id=catalog["a"]["id"]
    )
    assert item["code"] == "LOWER-CODE" and item["name"] == "标准名称"
    assert (
        client.post(
            f"{ROOT}/courses",
            json={"code": "lower-code", "name": "duplicate", "school_id": catalog["a"]["id"]},
        ).status_code
        == 409
    )
    create(client, "courses", "LOWER-CODE", school_id=catalog["b"]["id"])
    path = f"{ROOT}/courses/{item['id']}"
    for payload in [
        {},
        {"name": " "},
        {"name": None},
        {"code": "bad code"},
        {"school_id": catalog["b"]["id"]},
        {"sort_order": -1},
    ]:
        assert client.patch(path, json=payload).status_code == 422
    assert (
        client.patch(f"{ROOT}/schools/{catalog['a']['id']}", json={"major_ids": []}).status_code
        == 422
    )
    assert (
        client.post(
            f"{ROOT}/colleges", json={"code": "X", "name": "x", "school_id": str(uuid.uuid4())}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{ROOT}/majors", json={"code": "X", "name": "x", "college_id": str(uuid.uuid4())}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/courses?limit=101").status_code == 422
    assert client.get("/api/v1/courses?offset=-1").status_code == 422
    assert client.get(f"/api/v1/courses/{uuid.uuid4()}").status_code == 404


def test_single_school_mode_scopes_lists_details_and_protects_default(client, catalog):
    path = f"{ROOT}/settings"
    assert client.put(path, json={"single_school": True}).status_code == 422
    assert (
        client.put(
            path, json={"single_school": True, "default_school_id": str(uuid.uuid4())}
        ).status_code
        == 422
    )
    assert (
        client.put(
            path, json={"single_school": True, "default_school_id": catalog["a"]["id"]}
        ).status_code
        == 200
    )
    for kind, expected in [("schools", 1), ("colleges", 2), ("majors", 3), ("courses", 1)]:
        assert client.get(f"/api/v1/{kind}").json()["total"] == expected
    assert client.get(f"/api/v1/courses?school_id={catalog['b']['id']}").json()["total"] == 0
    assert client.get(f"/api/v1/courses/{catalog['other']['id']}").status_code == 404
    assert client.get(f"/api/v1/colleges/{catalog['c3']['id']}").status_code == 404
    assert client.get(f"{ROOT}/schools").json()["total"] == 2
    assert (
        client.patch(f"{ROOT}/schools/{catalog['a']['id']}", json={"is_active": False}).status_code
        == 409
    )
    assert client.delete(f"{ROOT}/schools/{catalog['a']['id']}").status_code == 409
    assert (
        client.put(path, json={"single_school": False, "default_school_id": None}).status_code
        == 200
    )
    assert client.get("/api/v1/courses").json()["total"] == 2


def test_deactivation_visibility_and_no_active_child_of_inactive_parent(client, catalog):
    c1, a, course = catalog["c1"]["id"], catalog["a"]["id"], catalog["course"]["id"]
    new_major = create(client, "majors", "NEW", college_id=c1)
    assert client.patch(f"{ROOT}/colleges/{c1}", json={"is_active": False}).status_code == 200
    assert client.get(f"/api/v1/majors?college_id={c1}").json()["total"] == 0
    assert client.get(f"/api/v1/courses?college_id={c1}").json()["total"] == 0
    assert len(client.get(f"/api/v1/courses/{course}").json()["majors"]) == 1
    assert (
        client.patch(f"{ROOT}/majors/{catalog['m1']['id']}", json={"is_active": True}).status_code
        == 422
    )
    assert (
        client.patch(f"{ROOT}/courses/{course}", json={"major_ids": [new_major["id"]]}).status_code
        == 422
    )
    assert (
        client.patch(
            f"{ROOT}/courses/{course}",
            json={"name": "Updated metadata", "major_ids": catalog["course"]["major_ids"]},
        ).status_code
        == 200
    )
    assert client.patch(f"{ROOT}/schools/{a}", json={"is_active": False}).status_code == 200
    assert client.get(f"/api/v1/colleges?school_id={a}").json()["total"] == 0
    assert client.get(f"/api/v1/courses/{course}").status_code == 404
    assert (
        client.put(
            f"{ROOT}/settings", json={"single_school": True, "default_school_id": a}
        ).status_code
        == 422
    )
    assert client.patch(f"{ROOT}/courses/{course}", json={"is_active": True}).status_code == 422
    assert client.patch(f"{ROOT}/schools/{a}", json={"is_active": True}).status_code == 200
    assert client.get(f"/api/v1/courses/{course}").status_code == 200
    assert client.patch(f"{ROOT}/courses/{course}", json={"is_active": False}).status_code == 200
    assert client.get(f"/api/v1/courses/{course}").status_code == 404


def test_delete_references_then_dependents_and_audit(client, catalog, db):
    for kind, key in [("schools", "a"), ("colleges", "c1"), ("majors", "m1")]:
        assert client.delete(f"{ROOT}/{kind}/{catalog[key]['id']}").status_code == 409
    assert client.delete(f"{ROOT}/courses/{catalog['course']['id']}").status_code == 204
    assert (
        db.scalar(
            select(func.count())
            .select_from(CourseMajor)
            .where(CourseMajor.course_id == uuid.UUID(catalog["course"]["id"]))
        )
        == 0
    )
    for kind, keys in [
        ("majors", ["m1", "m2", "m3"]),
        ("colleges", ["c1", "c2"]),
        ("schools", ["a"]),
    ]:
        for key in keys:
            assert client.delete(f"{ROOT}/{kind}/{catalog[key]['id']}").status_code == 204
    log = db.scalar(select(AuditLog).where(AuditLog.action == "taxonomy.courses.delete"))
    assert log.details["before"]["code"] == "COMMON"
    assert log.details["before"]["major_ids"]


def test_resource_type_crud_and_audit_atomicity(client, db, monkeypatch):
    login(client)
    item = create(client, "resource-types", "CUSTOM", name="可配置类型")
    assert client.get("/api/v1/resource-types").json()["total"] == 10
    assert (
        client.patch(
            f"{ROOT}/resource-types/{item['id']}", json={"name": "新名称", "is_active": False}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/resource-types").json()["total"] == 9
    assert client.get(f"{ROOT}/resource-types").json()["total"] == 10
    log = db.scalar(select(AuditLog).where(AuditLog.action == "taxonomy.resource-types.update"))
    assert log.details["before"]["name"] == "可配置类型"
    assert log.details["after"]["name"] == "新名称"

    def fail(*args, **kwargs):
        raise SQLAlchemyError("synthetic audit failure")

    monkeypatch.setattr("app.taxonomy.api.record_audit", fail)
    assert (
        client.patch(f"{ROOT}/resource-types/{item['id']}", json={"name": "rollback"}).status_code
        == 503
    )
    assert db.get(ResourceType, uuid.UUID(item["id"])).name == "新名称"
    assert client.delete(f"{ROOT}/resource-types/{item['id']}").status_code == 503
    assert db.get(ResourceType, uuid.UUID(item["id"])) is not None
    assert (
        client.post(f"{ROOT}/schools", json={"name": "rollback", "code": "ROLLBACK"}).status_code
        == 503
    )
    assert db.scalar(select(func.count()).select_from(School)) == 0


def test_runtime_role_has_taxonomy_grants_without_settings_row_deletion(db):
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE campus_app"))
        school = uuid.uuid4()
        db.execute(
            text("INSERT INTO schools (id,code,name) VALUES (:id,'RUNTIME','Runtime')"),
            {"id": school},
        )
        db.execute(
            text("UPDATE catalog_settings SET single_school=true,default_school_id=:id"),
            {"id": school},
        )
        assert (
            db.execute(text("SELECT name FROM schools WHERE id=:id"), {"id": school}).scalar()
            == "Runtime"
        )
        db.execute(text("UPDATE catalog_settings SET single_school=false,default_school_id=NULL"))
        db.execute(text("DELETE FROM schools WHERE id=:id"), {"id": school})
        db.execute(text("RESET ROLE"))
    for sql in [
        "DELETE FROM catalog_settings",
        "INSERT INTO catalog_settings (id) VALUES (1)",
        "DELETE FROM permissions WHERE code='taxonomy.manage'",
    ]:
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("SET LOCAL ROLE campus_app"))
            db.execute(text(sql))


def test_forward_migration_preserves_existing_owner_users_and_audit(engine):
    schema = "taxonomy_migration_test_" + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = create_engine(TEST_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0001_identity")
        with Session(isolated) as session, session.begin():
            owner = create_owner(
                session,
                RegisterInput(
                    email="migration@example.edu", password=PASSWORD, display_name="Existing owner"
                ),
            )
            owner_id = owner.id
            student = User(
                email="existing-student@example.edu",
                password_hash=owner.password_hash,
                display_name="Existing student",
            )
            session.add(student)
            session.flush()
            student_id = student.id
            session.add(UserRole(user_id=student_id, role_code="USER"))
            session.add(
                UserPermission(user_id=student_id, permission_code="document.upload", allowed=True)
            )
            auth_session = AuthSession(
                user_id=student_id,
                token_hash="f" * 64,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
            session.add(auth_session)
            session.flush()
            session_id = auth_session.id
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with Session(isolated) as session:
            assert session.get(SystemIdentity, 1).owner_user_id == owner_id
            assert session.get(User, owner_id).display_name == "Existing owner"
            assert session.get(User, student_id).display_name == "Existing student"
            assert session.get(UserRole, (student_id, "USER")) is not None
            assert session.get(UserPermission, (student_id, "document.upload")).allowed is True
            assert session.get(AuthSession, session_id).token_hash == "f" * 64
            assert session.scalar(select(func.count()).select_from(AuditLog)) == 1
            assert session.scalar(select(func.count()).select_from(ResourceType)) == 9
            assert session.scalar(select(func.count()).select_from(School)) == 0
        with pytest.raises(DBAPIError), isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0001_identity")
    finally:
        isolated.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
