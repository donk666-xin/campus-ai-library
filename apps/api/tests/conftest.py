import os
from collections.abc import Generator
from pathlib import Path

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

# Tests never silently use a deployment database.
TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_URL or not (make_url(TEST_URL).database or "").endswith("_test"):
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated PostgreSQL database ending in _test")
os.environ.update(
    {
        "DATABASE_URL": TEST_URL,
        "REDIS_URL": "redis://localhost:6379/15",
        "SECRET_KEY": "test-only-secret-never-use-in-production-123456789",
        "ENVIRONMENT": "test",
        "PUBLIC_ORIGIN": "http://testserver",
        "COOKIE_SECURE": "false",
        "AUTH_IP_LIMIT": "1000",
        "AUTH_ACCOUNT_LIMIT": "1000",
    }
)

from app.bootstrap import create_owner  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import get_db  # noqa: E402
from app.dependencies import get_redis  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import User, UserRole  # noqa: E402
from app.schemas import RegisterInput  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "A-test-password-123!"


@pytest.fixture(scope="session")
def engine() -> Generator[Engine]:
    command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")
    engine = create_engine(TEST_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Generator[Session]:
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()


@pytest.fixture
def accounts(db: Session) -> dict[str, User]:
    owner = create_owner(
        db,
        RegisterInput(
            email="owner@example.edu",
            password=PASSWORD,
            display_name="Owner",
        ),
    )
    users = {"owner": owner}
    for name, role in [("admin", "ADMIN"), ("student", "USER"), ("other", "USER")]:
        user = User(
            email=f"{name}@example.edu", password_hash=hash_password(PASSWORD), display_name=name
        )
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_code=role))
        users[name] = user
    db.commit()
    return users


@pytest.fixture
def fake_redis() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def client(db: Session, accounts: dict[str, User], fake_redis: fakeredis.FakeRedis):
    get_settings.cache_clear()
    app = create_app()

    def override_db():
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        yield client
    app.dependency_overrides.clear()


def login(client: TestClient, name: str = "owner") -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": f"{name}@example.edu",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    client.headers["X-CSRF-Token"] = data["csrf_token"]
    return data
