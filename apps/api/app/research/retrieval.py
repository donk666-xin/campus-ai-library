import re
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, Literal

from sqlalchemy import Select, func, or_, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.documents.models import Document, DocumentChunk, DocumentSection
from app.documents.service import public_documents
from app.research.embedding import Embedder, normalized
from app.research.models import ChunkEmbedding, EmbeddingJob
from app.search.service import SearchQuery


def process_query(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip()[:500]


def visible_chunks(db: Session, query: SearchQuery) -> Select[tuple[DocumentChunk]]:
    docs = public_documents(db).where(Document.processing_stage == "READY")
    for field in ("course_id", "resource_type_id", "year", "file_type", "uploader_id"):
        if value := getattr(query, field):
            docs = docs.where(getattr(Document, field) == value)
    return select(DocumentChunk).where(
        DocumentChunk.document_id.in_(docs.with_only_columns(Document.id))
    )


def retrieve(
    db: Session,
    query: SearchQuery,
    encoder: Embedder,
    mode: Literal["semantic", "hybrid"] = "hybrid",
) -> dict[str, Any]:
    question = process_query(query.q)
    if not question or not re.search(r"\w", question):
        return {"items": [], "has_more": False, "indexed": False}
    # Loading a model never downloads assets and query encoding never contacts a vendor.
    key = encoder.model_key
    vector = normalized(encoder.encode([question], query=True)[0])
    candidates = visible_chunks(db, query).with_only_columns(DocumentChunk.id)
    distance = ChunkEmbedding.vector.cosine_distance(vector)
    db.execute(text("SET LOCAL hnsw.iterative_scan = 'strict_order'"))
    semantic = db.execute(
        select(ChunkEmbedding.chunk_id, distance.label("distance"))
        .join(DocumentChunk, DocumentChunk.id == ChunkEmbedding.chunk_id)
        .join(EmbeddingJob, EmbeddingJob.document_id == DocumentChunk.document_id)
        .where(
            ChunkEmbedding.chunk_id.in_(candidates),
            ChunkEmbedding.model_key == key,
            EmbeddingJob.status == "READY",
            EmbeddingJob.model_key == key,
            distance <= 1 - get_settings().semantic_min_score,
        )
        # Keep the distance operator first and alone so pgvector can use HNSW.
        .order_by(distance)
        .limit(60)
    ).all()
    lexical: Sequence[Any] = []
    if mode == "hybrid":
        tsquery = func.plainto_tsquery("simple", question)
        rank = func.ts_rank_cd(DocumentChunk.search_vector, tsquery)
        similarity = func.similarity(DocumentChunk.search_text, question.lower())
        words = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{1,40}", question)[:8]
        lexical = db.execute(
            select(DocumentChunk.id)
            .where(
                DocumentChunk.id.in_(candidates),
                or_(
                    DocumentChunk.search_vector.op("@@")(tsquery),
                    similarity >= 0.15,
                    DocumentChunk.search_text.contains(question.lower(), autoescape=True),
                    *[
                        DocumentChunk.search_text.contains(w.lower(), autoescape=True)
                        for w in words
                    ],
                ),
            )
            .order_by((rank + similarity).desc(), DocumentChunk.id)
            .limit(60)
        ).all()
    scores: dict[uuid.UUID, float] = defaultdict(float)
    similarities = {}
    for index, row in enumerate(semantic):
        scores[row.chunk_id] += 1 / (60 + index + 1)
        similarities[row.chunk_id] = 1 - row.distance
    for index, row in enumerate(lexical):
        scores[row.id] += 1 / (60 + index + 1)
    ordered = sorted(scores, key=lambda k: (-scores[k], str(k)))
    # Resolve metadata from the authorized source rows, never from model output.
    rows = (
        db.execute(
            select(
                DocumentChunk,
                Document.title,
                Document.file_type,
                Document.sha256,
                DocumentSection.title.label("section"),
            )
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(DocumentSection, DocumentSection.id == DocumentChunk.section_id)
            .where(DocumentChunk.id.in_(ordered), DocumentChunk.id.in_(candidates))
        ).all()
        if ordered
        else []
    )
    found = {r.DocumentChunk.id: r for r in rows}
    items: list[dict[str, Any]] = []
    per_document: dict[uuid.UUID, int] = defaultdict(int)
    for chunk_id in ordered:
        if chunk_id not in found:
            continue
        row = found[chunk_id]
        chunk = row.DocumentChunk
        if per_document[chunk.document_id] >= 3:
            continue
        per_document[chunk.document_id] += 1
        items.append(
            {
                "document_id": str(chunk.document_id),
                "document_title": row.title,
                "page_number": chunk.page_number,
                "chunk_id": str(chunk.id),
                "section": row.section,
                "section_id": str(chunk.section_id),
                "snippet": chunk.text_content[:1200],
                "score": scores[chunk.id],
                "semantic_similarity": similarities.get(chunk.id),
                "location": {
                    "document_id": str(chunk.document_id),
                    "page_number": chunk.page_number,
                    "chunk_id": str(chunk.id),
                    "file_hash": row.sha256,
                    "text_range": {
                        "start": chunk.start_offset,
                        "end": chunk.end_offset,
                        "source": "section_text",
                        "unit": "codepoint",
                    },
                    "location": {"version": 1, "section_id": str(chunk.section_id)},
                },
                "href": (
                    f"/documents/{chunk.document_id}/read?chunk_id={chunk.id}"
                    f"&page={chunk.page_number}"
                )
                if row.file_type == "pdf" and chunk.page_number
                else f"/documents/{chunk.document_id}?chunk_id={chunk.id}",
            }
        )
    indexed = bool(
        db.scalar(
            select(ChunkEmbedding.chunk_id)
            .join(DocumentChunk, DocumentChunk.id == ChunkEmbedding.chunk_id)
            .join(EmbeddingJob, EmbeddingJob.document_id == DocumentChunk.document_id)
            .where(
                ChunkEmbedding.chunk_id.in_(candidates),
                ChunkEmbedding.model_key == key,
                EmbeddingJob.status == "READY",
                EmbeddingJob.model_key == key,
            )
            .limit(1)
        )
    )
    return {
        "items": items[query.offset : query.offset + query.limit],
        "has_more": len(items) > query.offset + query.limit,
        "indexed": indexed,
        "mode": mode,
        "model_key": key,
        "notice": "结果来自有限候选集；尚未完成索引的资料只能参与文字检索。",
    }
