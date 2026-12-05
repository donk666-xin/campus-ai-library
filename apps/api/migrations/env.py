from logging.config import fileConfig

from alembic import context
from pgvector.sqlalchemy import Vector
from sqlalchemy import create_engine, pool

from app import models  # noqa: F401
from app.ai import models as ai_models  # noqa: F401
from app.ai_reading import models as ai_reading_models  # noqa: F401
from app.config import get_settings
from app.db import Base
from app.documents import models as document_models  # noqa: F401
from app.platform import SiteSettings  # noqa: F401
from app.reader import models as reader_models  # noqa: F401
from app.research import models as research_models  # noqa: F401
from app.taxonomy import models as taxonomy_models  # noqa: F401
from app.tips import models as tips_models  # noqa: F401

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
url = get_settings().database_url.get_secret_value()
target_metadata = Base.metadata


def compare_types(ctx, inspected_column, metadata_column, inspected_type, metadata_type):
    # PostgreSQL reflection omits the public qualifier; dimensions still must match.
    if isinstance(inspected_type, Vector) and isinstance(metadata_type, Vector):
        return inspected_type.dim != metadata_type.dim
    return None


if context.is_offline_mode():
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=compare_types,
    )
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    context.configure(
        connection=config.attributes["connection"],
        target_metadata=target_metadata,
        compare_type=compare_types,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=compare_types
        )
        with context.begin_transaction():
            context.run_migrations()
