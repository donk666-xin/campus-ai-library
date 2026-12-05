"""Real PostgreSQL transactions, separate clients and sessions; no shared-session race tests."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.bootstrap import create_owner
from app.config import get_settings
from app.db import get_db
from app.dependencies import get_redis
from app.documents.models import Document, ProcessingJob
from app.documents.worker import claim, run_pipeline
from app.main import create_app
from app.models import User, UserRole
from app.schemas import RegisterInput
from app.security import hash_password
from app.taxonomy.models import Course, ResourceType, School
from app.tips.models import PaymentEvent, TipOrder, TipPreference
from tests.conftest import PASSWORD, TEST_URL, login
from tests.test_documents import MemoryStorage
from tests.test_search_stars import document
from tests.test_tips_platform import WEBHOOK_SECRET, callback, event


@pytest.fixture
def committed(engine, monkeypatch):
    schema = "v1_concurrency_" + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = create_engine(
        TEST_URL,
        connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 5},
        hide_parameters=True,
    )
    clients = []
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", WEBHOOK_SECRET)
    get_settings.cache_clear()
    try:
        migration = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with isolated.begin() as connection:
            migration.attributes["connection"] = connection
            command.upgrade(migration, "head")
        with Session(isolated) as db:
            owner = create_owner(
                db,
                RegisterInput(email="owner@example.edu", password=PASSWORD, display_name="owner"),
            )
            payer = User(
                email="student@example.edu",
                password_hash=hash_password(PASSWORD),
                display_name="student",
            )
            school = School(code="RACE", name="并发测试大学")
            db.add_all([payer, school])
            db.flush()
            db.add(UserRole(user_id=payer.id, role_code="USER"))
            db.add(TipPreference(user_id=owner.id, enabled=True))
            course = Course(code="RACE101", name="并发控制", school_id=school.id)
            db.add(course)
            db.flush()
            kind = db.scalars(select(ResourceType)).first()
            doc, _ = document(db, (course, kind, owner))
            identifiers = (str(doc.id), str(course.id), str(kind.id))
        app = create_app()
        redis = fakeredis.FakeRedis(decode_responses=True)

        def database():
            with Session(isolated) as db:
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_redis] = lambda: redis

        def client(name):
            result = TestClient(app, headers={"Origin": "http://testserver"})
            clients.append(result)
            login(result, name)
            return result

        yield isolated, identifiers, client
    finally:
        for client in clients:
            client.close()
        isolated.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        get_settings.cache_clear()


def parallel(functions):
    barrier = Barrier(len(functions))

    def run(fn):
        barrier.wait(timeout=15)
        return fn()

    with ThreadPoolExecutor(max_workers=len(functions)) as executor:
        return list(executor.map(run, functions))


def test_concurrent_orders_and_duplicate_webhooks(committed):
    engine, ids, client = committed
    clients = [client("student") for _ in range(6)]
    body = {
        "resource_id": ids[0],
        "amount_minor": 250,
        "currency": "CNY",
        "idempotency_key": str(uuid.uuid4()),
    }
    responses = parallel([lambda c=c: c.post("/api/v1/tips/orders", json=body) for c in clients])
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    assert len({r.json()["id"] for r in responses}) == 1
    paid = event(responses[0].json())
    responses = parallel([lambda c=c: callback(c, paid) for c in clients])
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(TipOrder)) == 1
        assert db.scalar(select(TipOrder.status)) == "PAID"
        assert (
            db.scalar(
                select(func.count())
                .select_from(PaymentEvent)
                .where(PaymentEvent.event_id == paid["event_id"])
            )
            == 1
        )


def test_concurrent_upload_quota_single_transfer_and_worker_claim(committed, monkeypatch):
    engine, ids, client = committed
    clients = [client("owner") for _ in range(6)]
    body = {
        "filename": "并发上传.txt",
        "course_id": ids[1],
        "resource_type_id": ids[2],
        "year": 2026,
    }
    responses = parallel(
        [lambda c=c: c.post("/api/v1/documents/uploads", json=body) for c in clients]
    )
    assert sorted(r.status_code for r in responses) == [201] * 5 + [429]
    doc_id = next(r.json()["id"] for r in responses if r.status_code == 201)
    storage = MemoryStorage()
    monkeypatch.setattr("app.documents.api.get_storage", lambda: storage)
    responses = parallel(
        [
            lambda c=c: c.put(
                f"/api/v1/documents/uploads/{doc_id}/content",
                content=b"Concurrent upload content",
                headers={"content-type": "text/plain"},
            )
            for c in clients[:2]
        ]
    )
    assert sorted(r.status_code for r in responses) == [202, 409], [r.text for r in responses]
    assert len(storage.objects) == 1

    def factory():
        return Session(engine)

    claims = parallel([lambda: claim(factory, get_settings()) for _ in range(6)])
    acquired = [value for value in claims if value]
    assert len(acquired) == 1
    run_pipeline(*acquired[0], factory=factory, store=storage)
    with Session(engine) as db:
        doc = db.get(Document, uuid.UUID(doc_id))
        assert doc.status == "PENDING_REVIEW" and doc.processing_stage == "READY"
        assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 1
