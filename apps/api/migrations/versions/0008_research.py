"""Local embedding index and library research."""

import sqlalchemy as sa
from alembic import op

from app.research.models import PublicVector

revision = "0008_research"
down_revision = "0007_ai_reading"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.create_table(
        "chunk_embeddings",
        sa.Column(
            "chunk_id",
            sa.Uuid(),
            sa.ForeignKey("document_chunks.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model_key", sa.String(160), nullable=False),
        sa.Column("vector", PublicVector(512), nullable=False),
    )
    op.create_index("ix_chunk_embeddings_model_key", "chunk_embeddings", ["model_key"])
    op.create_index(
        "ix_embeddings_cosine",
        "chunk_embeddings",
        ["vector"],
        postgresql_using="hnsw",
        postgresql_ops={"vector": "public.vector_cosine_ops"},
    )
    op.create_table(
        "embedding_jobs",
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="QUEUED"),
        sa.Column("model_key", sa.String(160)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease", sa.Uuid()),
        sa.Column("deadline", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(64)),
        sa.CheckConstraint(
            "status IN ('QUEUED','RUNNING','READY','FAILED')", name="embedding_job_status"
        ),
    )
    op.alter_column("ai_conversations", "document_id", nullable=True)
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON chunk_embeddings, embedding_jobs TO campus_app"
    )


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM ai_conversations WHERE document_id IS NULL)
        OR EXISTS (SELECT 1 FROM ai_reading_turns WHERE request_data->>'scope' = 'library') THEN
        RAISE EXCEPTION 'Refusing to discard library research conversations'; END IF; END $$""")
    op.alter_column("ai_conversations", "document_id", nullable=False)
    op.drop_table("embedding_jobs")
    op.drop_table("chunk_embeddings")
    # vector may be used by other schemas; never drop a shared extension.
