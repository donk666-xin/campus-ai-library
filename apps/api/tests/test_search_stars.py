import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.bootstrap import create_owner
from app.documents.models import Document, DocumentChunk, DocumentSection, DocumentStar
from app.documents.service import now
from app.documents.stars import set_star, star_state
from app.models import AuditLog, User, UserPermission, UserRole
from app.schemas import RegisterInput
from app.search.service import PostgresSearchService, SearchQuery
from app.taxonomy.models import Course, ResourceType, School
from tests.conftest import PASSWORD, TEST_URL, login


@pytest.fixture
def catalog(db, accounts):
    school = School(code="SEARCH", name="测试大学")
    db.add(school)
    db.flush()
    course = Course(code="S401", name="数据结构", school_id=school.id)
    kind = db.scalars(select(ResourceType)).first()
    db.add(course)
    db.commit()
    return course, kind, accounts["owner"]


def document(db, catalog, *, body="正文内容", page=3, **fields):
    course, kind, owner = catalog
    values = dict(
        title="学习资料",
        course_id=course.id,
        resource_type_id=kind.id,
        uploader_id=owner.id,
        year=2026,
        filename="resource.pdf",
        file_type="pdf",
        declared_mime="application/pdf",
        status="PUBLISHED",
        processing_stage="READY",
        upload_expires_at=now() + timedelta(minutes=10),
    )
    values.update(fields)
    doc = Document(**values)
    db.add(doc)
    db.flush()
    section = DocumentSection(
        document_id=doc.id,
        ordinal=0,
        title="第三页",
        kind="PAGE",
        page_number=page,
        text_content=body,
    )
    db.add(section)
    db.flush()
    chunk = DocumentChunk(
        document_id=doc.id,
        section_id=section.id,
        ordinal=0,
        page_number=page,
        start_offset=0,
        end_offset=len(body),
        text_content=body,
    )
    db.add(chunk)
    db.commit()
    return doc, chunk


def search(client, **params):
    result = client.get("/api/v1/search", params=params)
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize(
    "field,value,query",
    [
        ("title", "Linear Algebra notes", "algebra"),
        ("title", "大学线性代数复习讲义", "线性代数"),
        ("tags", ["Python"], "python"),
        ("tags", ["中文知识点"], "知识"),
        ("keywords", ["递归算法"], "递归"),
        ("description", "Photosynthesis explanation", "photosynthesis"),
        ("body", "图的广度优先遍历与 Dijkstra shortest paths", "广度优先"),
        ("body", "Matrices and eigenvalues", "eigenvalues"),
    ],
)
def test_search_all_metadata_and_extracted_text(client, db, catalog, field, value, query):
    doc, chunk = document(db, catalog, **{field: value})
    document(db, catalog, title="完全不同的文档")
    result = search(client, q=query)
    assert result["total"] == 1
    item = result["items"][0]
    assert item["id"] == str(doc.id)
    assert query.lower() in item["matched_snippet"].lower()
    assert item["course_name"] == "数据结构" and item["star_count"] == 0
    assert "object_key" not in item and "search_vector" not in item
    if field == "body":
        assert item["page_number"] == 3 and item["chunk_id"] == str(chunk.id)
    else:
        assert item["page_number"] is None and item["chunk_id"] is None


def test_course_rename_and_generated_indexes_update_immediately(client, db, catalog):
    doc, chunk = document(db, catalog, title="oldterm")
    assert search(client, q="数据结构")["total"] == 1
    catalog[0].name = "离散数学"
    doc.title, doc.keywords, chunk.text_content = "newterm", ["新关键词"], "changedbody"
    db.commit()
    assert search(client, q="数据结构")["total"] == 0
    for query in ["离散数学", "newterm", "新关键词", "changedbody", "S401"]:
        assert search(client, q=query)["total"] == 1
    assert search(client, q="oldterm")["total"] == 0


def test_filters_multi_term_and_stable_pagination(client, db, catalog, accounts):
    doc, _ = document(
        db,
        catalog,
        title="Graph guide",
        body="Breadth first traversal",
        uploader_id=accounts["student"].id,
        file_type="txt",
        year=2025,
    )
    document(db, catalog, title="Other Graph guide", body="Breadth first traversal")
    filters = dict(
        course_id=str(doc.course_id),
        resource_type_id=str(doc.resource_type_id),
        year=2025,
        file_type="txt",
        uploader_id=str(accounts["student"].id),
    )
    result = search(client, q="graph traversal", **filters)
    assert result["total"] == 1 and result["items"][0]["id"] == str(doc.id)
    for field, wrong in [
        ("course_id", str(uuid.uuid4())),
        ("resource_type_id", str(uuid.uuid4())),
        ("year", 2020),
        ("file_type", "docx"),
        ("uploader_id", str(uuid.uuid4())),
    ]:
        assert search(client, **{**filters, field: wrong})["total"] == 0
    first = search(client, q="graph", limit=1)
    second = search(client, q="graph", limit=1, offset=1)
    assert first["total"] == second["total"] == 2
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert search(client, offset=20)["total"] == 2
    assert not search(client, offset=20)["items"]
    assert not search(client, q="% %;")["items"]
    assert not search(client, q="' OR 1=1 --")["items"]
    assert client.get("/api/v1/search?q=" + "x" * 201).status_code == 422
    assert client.get("/api/v1/search?sort=invalid").status_code == 422
    assert (
        client.get(
            "/api/v1/search", params={"q": "one two three four five six seven eight nine"}
        ).status_code
        == 422
    )


def test_visibility_location_and_starred_isolation(client, db, catalog, accounts):
    visible, chunk = document(db, catalog, body="uniqueneedle")
    for status in ["UPLOADING", "PROCESSING", "PENDING_REVIEW", "REJECTED", "FAILED"]:
        document(db, catalog, title="uniqueneedle", status=status)
    removed, foreign = document(db, catalog, title="uniqueneedle", deleted_at=now())
    assert search(client, q="uniqueneedle")["total"] == 1
    assert client.get(f"/api/v1/documents/{visible.id}/location/{chunk.id}").status_code == 401
    login(client, "student")
    located = client.get(f"/api/v1/documents/{visible.id}/location/{chunk.id}")
    assert located.status_code == 200 and located.json()["page_number"] == 3
    assert located.json()["text"] == "uniqueneedle"
    assert client.get(f"/api/v1/documents/{visible.id}/location/{foreign.id}").status_code == 404
    assert client.get(f"/api/v1/documents/{removed.id}/location/{foreign.id}").status_code == 404
    assert client.put(f"/api/v1/documents/{visible.id}/star").status_code == 200
    assert client.get("/api/v1/users/me/starred").json()["total"] == 1
    login(client, "other")
    assert client.get("/api/v1/users/me/starred").json()["total"] == 0
    visible.status = "PENDING_REVIEW"
    db.commit()
    assert search(client, q="uniqueneedle")["total"] == 0
    assert client.put(f"/api/v1/documents/{visible.id}/star").status_code == 404
    login(client, "student")
    assert client.get("/api/v1/users/me/starred").json()["total"] == 0
    assert client.delete(f"/api/v1/documents/{visible.id}/star").status_code == 200


def test_hidden_school_and_disabled_course_excluded(client, db, catalog):
    document(db, catalog, title="visibilityneedle")
    catalog[0].is_active = False
    db.commit()
    assert search(client, q="visibilityneedle")["total"] == 0
    catalog[0].is_active = True
    school = db.get(School, catalog[0].school_id)
    school.is_active = False
    db.commit()
    assert search(client, q="visibilityneedle")["total"] == 0
    assert client.get("/api/v1/documents/popular").json()["total"] == 0
    assert not client.get("/api/v1/search/uploaders").json()["items"]


def test_ranking_relevance_stars_newest_and_recent(client, db, catalog, accounts):
    title, _ = document(db, catalog, title="Quantum guide", created_at=now() - timedelta(days=3))
    body, _ = document(db, catalog, body="quantum", created_at=now() - timedelta(days=1))
    tie, _ = document(db, catalog, title="Quantum guide", created_at=title.created_at)
    db.add(DocumentStar(user_id=accounts["owner"].id, document_id=tie.id))
    many_users = [
        User(email=f"rank{i}@example.edu", display_name="rank", password_hash="test-unused")
        for i in range(200)
    ]
    db.add_all(many_users)
    db.flush()
    db.add_all(
        [
            DocumentStar(
                user_id=user.id, document_id=body.id, created_at=now() - timedelta(days=60)
            )
            for user in many_users
        ]
    )
    for user in accounts.values():
        db.add(
            DocumentStar(
                user_id=user.id, document_id=body.id, created_at=now() - timedelta(days=60)
            )
        )
    db.commit()
    result = search(client, q="quantum")["items"]
    assert [r["id"] for r in result] == [str(tie.id), str(title.id), str(body.id)]
    assert search(client, q="quantum", sort="stars")["items"][0]["id"] == str(body.id)
    assert search(client, q="quantum", sort="newest")["items"][0]["id"] == str(body.id)
    recent = client.get("/api/v1/documents/popular?mode=recent").json()["items"]
    assert recent[0]["id"] == str(tie.id) and recent[0]["recent_star_count"] == 1
    assert client.get("/api/v1/documents/popular?mode=stars").json()["items"][0]["id"] == str(
        body.id
    )


def test_star_unstar_duplicate_permissions_and_audit_rollback(
    client, db, catalog, accounts, monkeypatch
):
    doc, _ = document(db, catalog)
    url = f"/api/v1/documents/{doc.id}/star"
    assert client.put(url).status_code == 401
    login(client, "student")
    for _ in range(3):
        response = client.put(url)
        assert response.json() == {"starred": True, "star_count": 1}
    assert client.get(f"/api/v1/documents/{doc.id}").json()["star_count"] == 1
    assert (
        db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "document.star")
        )
        == 1
    )
    for _ in range(3):
        assert client.delete(url).json() == {"starred": False}
    assert client.get(url).json() == {"starred": False, "star_count": 0}
    assert db.scalar(select(func.count()).select_from(DocumentStar)) == 0

    def audit_down(*args, **kwargs):
        raise SQLAlchemyError("private error")

    monkeypatch.setattr("app.documents.stars.record_audit", audit_down)
    assert client.put(url).status_code == 503
    assert client.get(url).json()["star_count"] == 0
    db.add(
        UserPermission(
            user_id=accounts["student"].id, permission_code="document.view", allowed=False
        )
    )
    db.commit()
    assert client.put(url).status_code == 403
    assert client.get("/api/v1/users/me/starred").status_code == 403
    assert (
        client.delete(url).status_code == 200
    )  # Can clear own bookmark even after permission loss.


def test_search_abstraction_is_replaceable(client):
    from app.search.service import get_search_service

    class Replacement:
        def search(self, db, query):
            return {"items": [], "total": 0, "adapter": query.q}

    client.app.dependency_overrides[get_search_service] = lambda: Replacement()
    assert search(client, q="adapter")["adapter"] == "adapter"


def test_duplicate_star_preserves_original_timestamp_and_runtime_grants(
    client, db, catalog, accounts
):
    doc, _ = document(db, catalog)
    old = now() - timedelta(days=60)
    db.add(DocumentStar(user_id=accounts["student"].id, document_id=doc.id, created_at=old))
    db.commit()
    login(client, "student")
    assert client.put(f"/api/v1/documents/{doc.id}/star").json()["star_count"] == 1
    assert db.get(DocumentStar, (accounts["student"].id, doc.id)).created_at == old
    assert (
        client.get("/api/v1/documents/popular?mode=recent").json()["items"][0]["recent_star_count"]
        == 0
    )
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE campus_app"))
        assert db.execute(text("SELECT count(*) FROM document_stars")).scalar() == 1
        assert (
            db.execute(
                text(
                    "SELECT title FROM documents WHERE search_vector @@ "
                    "plainto_tsquery('simple', '学习资料')"
                )
            ).scalar()
            == doc.title
        )
        db.execute(text("DELETE FROM document_stars WHERE document_id=:doc"), {"doc": doc.id})
        db.execute(
            text("INSERT INTO document_stars (user_id,document_id) VALUES (:user,:doc)"),
            {"user": accounts["student"].id, "doc": doc.id},
        )
        db.execute(text("RESET ROLE"))


def test_migration_backfills_existing_documents(engine):
    schema = "search_migration_test_" + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = create_engine(TEST_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0003_documents")
        doc_id, section_id, chunk_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        with Session(isolated) as db, db.begin():
            owner = create_owner(
                db,
                RegisterInput(
                    email="migration@example.edu", password=PASSWORD, display_name="existing owner"
                ),
            )
            school = School(code="OLD", name="原有大学")
            db.add(school)
            db.flush()
            course = Course(code="OLD101", name="原有课程", school_id=school.id)
            db.add(course)
            db.flush()
            kind = db.scalars(select(ResourceType)).first()
            db.execute(
                text("""INSERT INTO documents
                (id,title,course_id,resource_type_id,year,uploader_id,filename,file_type,declared_mime,
                 status,processing_stage,upload_expires_at,tags)
                VALUES (:id,'迁移前资料',:course,:kind,2026,:owner,
                        'old.pdf','pdf','application/pdf',
                        'PUBLISHED','READY',now(),CAST(:tags AS json))"""),
                {
                    "id": doc_id,
                    "course": course.id,
                    "kind": kind.id,
                    "owner": owner.id,
                    "tags": '["\\u6807\\u7b7e"]',
                },
            )
            db.execute(
                text("""INSERT INTO document_sections
                (id,document_id,ordinal,title,page_number,kind,text_content)
                VALUES (:section,:doc,0,'原章节',7,'PAGE','existingbody')"""),
                {"section": section_id, "doc": doc_id},
            )
            db.execute(
                text("""INSERT INTO document_chunks
                (id,document_id,section_id,ordinal,page_number,start_offset,end_offset,text_content)
                VALUES (:chunk,:doc,:section,0,7,0,12,'existingbody')"""),
                {"section": section_id, "doc": doc_id, "chunk": chunk_id},
            )
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with Session(isolated) as db:
            doc = db.get(Document, doc_id)
            assert doc.status == "PUBLISHED" and doc.keywords == []
            for query in ["迁移前", "标签", "existingbody"]:
                result = PostgresSearchService().search(db, SearchQuery(q=query))
                assert result["total"] == 1 and result["items"][0]["id"] == str(doc_id)
            assert db.scalar(select(func.count()).select_from(AuditLog)) == 1
            db.add(DocumentStar(user_id=doc.uploader_id, document_id=doc.id))
            db.commit()
        with pytest.raises(SQLAlchemyError), isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0003_documents")
    finally:
        isolated.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def test_concurrent_stars_with_independent_committed_connections(engine):
    schema = "star_test_" + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = create_engine(TEST_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with Session(isolated) as db:
            owner = create_owner(
                db,
                RegisterInput(email="owner@example.edu", password=PASSWORD, display_name="owner"),
            )
            school = School(code="RACE", name="并发测试大学")
            db.add(school)
            db.flush()
            course = Course(code="RACE101", name="并发控制", school_id=school.id)
            db.add(course)
            db.flush()
            kind = db.scalars(select(ResourceType)).first()
            doc, _ = document(db, (course, kind, owner))
            doc_id, owner_id = doc.id, owner.id
            users = []
            for number in range(8):
                user = User(
                    email=f"race{number}@example.edu",
                    password_hash="test-unused",
                    display_name="race",
                )
                db.add(user)
                db.flush()
                db.add(UserRole(user_id=user.id, role_code="USER"))
                users.append(user.id)
            db.commit()

        def concurrently(operations):
            barrier = Barrier(len(operations))

            def perform(operation):
                barrier.wait(timeout=15)
                with Session(isolated) as db, db.begin():
                    db.execute(text("SET LOCAL statement_timeout = '15s'"))
                    return set_star(db, doc_id, operation[0], operation[1], str(uuid.uuid4()))

            with ThreadPoolExecutor(max_workers=len(operations)) as workers:
                return list(workers.map(perform, operations))

        concurrently([(owner_id, True)] * 8)
        with Session(isolated) as db:
            assert star_state(db, doc_id, owner_id) == {"starred": True, "star_count": 1}
        concurrently([(user, True) for user in users])
        concurrently([(owner_id, False)] * 8)
        with Session(isolated) as db:
            assert star_state(db, doc_id, owner_id)["star_count"] == 8
            with pytest.raises(IntegrityError), db.begin_nested():
                db.add(DocumentStar(user_id=users[0], document_id=doc_id))
                db.flush()
        concurrently([(owner_id, bool(index % 2)) for index in range(8)])
        with Session(isolated) as db:
            count = db.scalar(select(func.count()).select_from(DocumentStar))
            added = db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.action == "document.star")
            )
            removed = db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "document.unstar")
            )
            assert count in (8, 9) and added - removed == count
            result = PostgresSearchService().search(db, SearchQuery())
            assert result["items"][0]["star_count"] == count
        concurrently([(user, False) for user in users])
        with Session(isolated) as db, db.begin():
            set_star(db, doc_id, owner_id, False, str(uuid.uuid4()))
            assert star_state(db, doc_id, owner_id)["star_count"] == 0
    finally:
        isolated.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
