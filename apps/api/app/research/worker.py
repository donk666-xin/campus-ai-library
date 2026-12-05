"""Small durable embedding queue, operated by the existing document worker."""

import uuid
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.documents.models import Document, DocumentChunk
from app.documents.service import now
from app.research.embedding import Embedder, get_embedder, normalized
from app.research.models import ChunkEmbedding, EmbeddingJob

Factory = Callable[[], Session]


def enqueue(db: Session, document_id: uuid.UUID) -> None:
    db.execute(
        insert(EmbeddingJob)
        .values(document_id=document_id, status="QUEUED", attempts=0)
        .on_conflict_do_update(
            index_elements=[EmbeddingJob.document_id],
            set_={
                "status": "QUEUED",
                "attempts": 0,
                "lease": None,
                "error_code": None,
                "model_key": None,
            },
        )
    )


def run_one(factory: Factory, embedder: Embedder | None = None) -> bool:
    encoder = embedder or get_embedder()
    # No model download here. Ordinary document parsing continues if local assets aren't ready.
    try:
        key = encoder.model_key
    except Exception:
        return False
    with factory() as db, db.begin():
        db.execute(
            update(EmbeddingJob)
            .where(EmbeddingJob.status == "RUNNING", EmbeddingJob.deadline < now())
            .values(status="FAILED", error_code="EMBEDDING_INTERRUPTED", lease=None)
        )
        candidates = db.scalars(
            select(Document.id)
            .outerjoin(EmbeddingJob, EmbeddingJob.document_id == Document.id)
            .where(
                Document.deleted_at.is_(None),
                Document.processing_stage == "READY",
                (EmbeddingJob.document_id.is_(None))
                | ((EmbeddingJob.status == "READY") & (EmbeddingJob.model_key != key)),
            )
            .order_by(Document.id)
            .limit(20)
        ).all()
        for doc_id in candidates:
            db.execute(
                insert(EmbeddingJob)
                .values(document_id=doc_id, status="QUEUED", attempts=0)
                .on_conflict_do_update(
                    index_elements=[EmbeddingJob.document_id],
                    set_={"status": "QUEUED", "attempts": 0},
                    where=(EmbeddingJob.status == "READY") & (EmbeddingJob.model_key != key),
                )
            )
        job = db.scalar(
            select(EmbeddingJob)
            .join(Document, Document.id == EmbeddingJob.document_id)
            .where(
                EmbeddingJob.status == "QUEUED",
                Document.deleted_at.is_(None),
                Document.processing_stage == "READY",
            )
            .order_by(EmbeddingJob.document_id)
            .with_for_update(of=EmbeddingJob, skip_locked=True)
            .limit(1)
        )
        if job is None:
            return False
        token, doc_id = uuid.uuid4(), job.document_id
        job.lease, job.status, job.attempts = token, "RUNNING", job.attempts + 1
        job.deadline = now() + timedelta(minutes=5)
    try:
        last = -1
        while True:
            with factory() as db:
                rows = db.execute(
                    select(DocumentChunk.id, DocumentChunk.ordinal, DocumentChunk.text_content)
                    .where(DocumentChunk.document_id == doc_id, DocumentChunk.ordinal > last)
                    .order_by(DocumentChunk.ordinal)
                    .limit(16)
                ).all()
            if not rows:
                break
            values = encoder.encode([r.text_content for r in rows])
            if len(values) != len(rows):
                raise ValueError("Invalid embedding batch")
            with factory() as db, db.begin():
                current = db.get(EmbeddingJob, doc_id, with_for_update=True)
                doc = db.get(Document, doc_id)
                if (
                    not current
                    or current.lease != token
                    or not doc
                    or doc.deleted_at
                    or doc.processing_stage != "READY"
                ):
                    return True
                for row, vector in zip(rows, values, strict=True):
                    vector = normalized(vector)
                    db.execute(
                        insert(ChunkEmbedding)
                        .values(chunk_id=row.id, model_key=key, vector=vector)
                        .on_conflict_do_update(
                            index_elements=[ChunkEmbedding.chunk_id],
                            set_={"model_key": key, "vector": vector},
                        )
                    )
                current.deadline = now() + timedelta(minutes=5)
            last = rows[-1].ordinal
        with factory() as db, db.begin():
            db.execute(
                update(EmbeddingJob)
                .where(EmbeddingJob.document_id == doc_id, EmbeddingJob.lease == token)
                .values(status="READY", model_key=key, error_code=None, lease=None)
            )
    except Exception:
        with factory() as db, db.begin():
            db.execute(
                update(EmbeddingJob)
                .where(EmbeddingJob.document_id == doc_id, EmbeddingJob.lease == token)
                .values(status="FAILED", error_code="EMBEDDING_FAILED", lease=None)
            )
    return True
