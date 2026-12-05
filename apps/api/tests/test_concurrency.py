import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.bootstrap import create_owner
from app.models import AuditLog, SystemIdentity, User
from app.schemas import RegisterInput
from tests.conftest import PASSWORD, TEST_URL


def test_concurrent_owner_bootstrap_creates_exactly_one_identity(engine):
    # Independent committed connections need a separate disposable schema.
    schema = "bootstrap_test_" + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = create_engine(TEST_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with isolated.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        barrier = Barrier(2)

        def bootstrap(number):
            barrier.wait(timeout=10)
            try:
                with Session(isolated) as session, session.begin():
                    create_owner(
                        session,
                        RegisterInput(
                            email=f"owner{number}@example.edu",
                            password=PASSWORD,
                            display_name="Owner",
                        ),
                    )
                return "created"
            except ValueError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(bootstrap, [1, 2]))
        assert sorted(results) == ["created", "rejected"]
        with Session(isolated) as session:
            assert session.scalar(select(func.count()).select_from(SystemIdentity)) == 1
            assert session.scalar(select(func.count()).select_from(User)) == 1
            assert session.scalar(select(func.count()).select_from(AuditLog)) == 1
    finally:
        isolated.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
