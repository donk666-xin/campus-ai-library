import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector  # type: ignore[import-untyped]
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PublicVector(Vector):  # type: ignore[misc]
    cache_ok = True

    def get_col_spec(self, **kw: object) -> str:
        return "public.vector(512)"


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"
    __table_args__ = (
        Index(
            "ix_embeddings_cosine",
            "vector",
            postgresql_using="hnsw",
            postgresql_ops={"vector": "public.vector_cosine_ops"},
        ),
    )
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="CASCADE"), primary_key=True
    )
    model_key: Mapped[str] = mapped_column(String(160), index=True)
    vector: Mapped[list[float]] = mapped_column(PublicVector(512))


class EmbeddingJob(Base):
    __tablename__ = "embedding_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','READY','FAILED')", name="embedding_job_status"
        ),
        Index("ix_embedding_jobs_status", "status", "document_id"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), default="QUEUED", server_default="QUEUED")
    model_key: Mapped[str | None] = mapped_column(String(160))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    lease: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
