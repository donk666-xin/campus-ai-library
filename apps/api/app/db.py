from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=get_settings().db_pool_size,
        max_overflow=get_settings().db_max_overflow,
        pool_timeout=10,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )


def get_db() -> Generator[Session]:
    with Session(get_engine()) as db:
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
