"""PostgreSQL search indexes and unique resource bookmarks."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_search_stars"
down_revision = "0003_documents"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
    op.add_column(
        "documents", sa.Column("keywords", sa.JSON(), server_default="[]", nullable=False)
    )
    op.add_column(
        "documents",
        sa.Column(
            "search_text",
            sa.Text(),
            sa.Computed(
                "lower(title || ' ' || tags::jsonb::text || ' ' || "
                "keywords::jsonb::text || ' ' || description)",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "setweight(to_tsvector('simple'::regconfig, title), 'A') || "
                "setweight(to_tsvector('simple'::regconfig, "
                "tags::jsonb::text || ' ' || keywords::jsonb::text), 'B') || "
                "setweight(to_tsvector('simple'::regconfig, description), 'C')",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "search_text",
            sa.Text(),
            sa.Computed("lower(text_content)", persisted=True),
            nullable=False,
        ),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple'::regconfig, text_content)", persisted=True),
            nullable=False,
        ),
    )
    for table, prefix in (("documents", "documents"), ("document_chunks", "chunks")):
        op.create_index(
            f"ix_{prefix}_search_vector", table, ["search_vector"], postgresql_using="gin"
        )
        op.create_index(
            f"ix_{prefix}_search_text",
            table,
            ["search_text"],
            postgresql_using="gin",
            postgresql_ops={"search_text": "public.gin_trgm_ops"},
        )
    op.create_table(
        "document_stars",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id"), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_stars_document_created", "document_stars", ["document_id", "created_at"])
    op.create_index("ix_stars_user_created", "document_stars", ["user_id", "created_at"])
    op.execute("GRANT SELECT, INSERT, DELETE ON document_stars TO campus_app")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM document_stars)
           OR EXISTS (SELECT 1 FROM documents WHERE keywords::jsonb::text <> '[]') THEN
            RAISE EXCEPTION 'Refusing to discard bookmarks or keywords; use a forward migration';
        END IF;
    END $$""")
    op.drop_table("document_stars")
    for table, prefix in (("documents", "documents"), ("document_chunks", "chunks")):
        op.drop_index(f"ix_{prefix}_search_text", table_name=table)
        op.drop_index(f"ix_{prefix}_search_vector", table_name=table)
        op.drop_column(table, "search_vector")
        op.drop_column(table, "search_text")
    op.drop_column("documents", "keywords")
    # pg_trgm may be shared with other applications; do not drop it.
