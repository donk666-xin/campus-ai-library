import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from app.ai_reading.models import Conversation
from app.audit import record_audit
from app.dependencies import DB, Auth, RedisDep
from app.documents.models import Document
from app.permissions import require_permission
from app.research.embedding import Embedder, EmbeddingError, get_embedder
from app.research.limits import limit_retrieval
from app.research.models import EmbeddingJob
from app.research.worker import enqueue
from app.search.service import SearchQuery, get_search_service

router = APIRouter(prefix="/api/v1", tags=["research"])
Encoder = Annotated[Embedder, Depends(get_embedder)]


@router.get("/search/semantic")
def semantic(
    auth: Auth,
    db: DB,
    encoder: Encoder,
    redis: RedisDep,
    q: str = Query(min_length=1, max_length=500),
    mode: Literal["semantic", "hybrid"] = "hybrid",
    course_id: uuid.UUID | None = None,
    resource_type_id: uuid.UUID | None = None,
    year: int | None = Query(None, ge=1900, le=2200),
    file_type: str | None = None,
    uploader_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0, le=120),
    limit: int = Query(24, ge=1, le=50),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    limit_retrieval(redis, auth.user.id)
    try:
        return get_search_service().retrieve(
            db,
            SearchQuery(
                q=q,
                course_id=course_id,
                resource_type_id=resource_type_id,
                year=year,
                file_type=file_type,
                uploader_id=uploader_id,
                offset=offset,
                limit=limit,
            ),
            encoder=encoder,
            mode=mode,
        )
    except EmbeddingError:
        raise HTTPException(503, str(EmbeddingError())) from None


@router.get("/research/conversations")
def conversations(
    auth: Auth, db: DB, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=50)
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == auth.user.id, Conversation.document_id.is_(None))
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [{"id": str(r.id), "created_at": r.created_at.isoformat()} for r in rows[:limit]],
        "has_more": len(rows) > limit,
    }


@router.post("/research/conversations", status_code=201)
def create(auth: Auth, db: DB) -> dict[str, str]:
    require_permission(db, auth.user.id, "ai.use")
    require_permission(db, auth.user.id, "document.view")
    row = Conversation(user_id=auth.user.id, document_id=None)
    db.add(row)
    db.flush()
    return {"id": str(row.id), "created_at": row.created_at.isoformat()}


@router.get("/admin/embeddings")
def jobs(
    auth: Auth, db: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.approve")
    rows = db.scalars(
        select(EmbeddingJob).order_by(EmbeddingJob.document_id).offset(offset).limit(limit + 1)
    ).all()
    return {
        "items": [
            {
                "document_id": str(r.document_id),
                "status": r.status,
                "attempts": r.attempts,
                "error_code": r.error_code,
            }
            for r in rows[:limit]
        ],
        "has_more": len(rows) > limit,
    }


@router.post("/admin/embeddings/{doc_id}/retry", status_code=204)
def retry(doc_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> None:
    require_permission(db, auth.user.id, "document.approve")
    doc = db.get(Document, doc_id)
    if not doc or doc.deleted_at:
        raise HTTPException(404, "资料不存在")
    if doc.processing_stage != "READY":
        raise HTTPException(409, "请先完成资料解析")
    row = db.get(EmbeddingJob, doc_id, with_for_update=True)
    if not row:
        raise HTTPException(404, "索引任务不存在")
    if row.status == "RUNNING":
        raise HTTPException(409, "索引正在运行")
    enqueue(db, doc_id)
    record_audit(db, auth.user.id, "embedding.retry", str(doc_id), request.state.request_id)
