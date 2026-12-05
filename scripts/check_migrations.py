"""Run only on an empty disposable PostgreSQL database ending in _test."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

url = os.environ["TEST_DATABASE_URL"]
if not (make_url(url).database or "").endswith("_test"):
    raise SystemExit("Refusing to run migration roundtrip on a non-test database")
os.environ["DATABASE_URL"] = url
engine = create_engine(url)
with engine.connect() as connection:
    if "users" in inspect(connection).get_table_names():
        if connection.scalar(text("SELECT count(*) FROM users")):
            raise SystemExit("Migration roundtrip requires an empty test database")
config = Config(str(Path(__file__).resolve().parents[1] / "apps/api/alembic.ini"))
command.upgrade(config, "head")
command.check(config)
command.downgrade(config, "base")
command.upgrade(config, "head")
command.check(config)
command.current(config)
print("PASS: upgrade, schema drift check, empty downgrade, re-upgrade")
