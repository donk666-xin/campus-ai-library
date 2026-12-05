import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.documents.models import Document, DocumentStar, ProcessingJob
from app.models import User
from app.permissions import effective_permissions
from app.taxonomy.models import Course, ResourceType
from app.taxonomy.service import active_school, public_courses

MANAGE = {"document.approve", "document.edit_all", "document.delete_all"}


def now() -> datetime:
    return datetime.now(UTC)


def check_taxonomy(db: Session, course_id: uuid.UUID, type_id: uuid.UUID) -> None:
    course = db.get(Course, course_id)
    resource_type = db.get(ResourceType, type_id)
    if (
        course is None
        or not course.is_active
        or resource_type is None
        or not resource_type.is_active
    ):
        raise HTTPException(422, "请选择已启用的课程及资料类型")
    active_school(db, course.school_id)


def public_documents(db: Session) -> Select[tuple[Document]]:
    return select(Document).where(
        Document.deleted_at.is_(None),
        Document.status == "PUBLISHED",
        Document.course_id.in_(public_courses(db).with_only_columns(Course.id)),
    )


def get_document(db: Session, doc_id: uuid.UUID, *, lock: bool = False) -> Document:
    stmt = select(Document).where(Document.id == doc_id, Document.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    doc = db.scalar(stmt.execution_options(populate_existing=True))
    if doc is None:
        raise HTTPException(404, "资料不存在或不可见")
    return doc


def authorize_private(db: Session, doc: Document, user: User) -> set[str]:
    permissions = effective_permissions(db, user.id)
    if user.id != doc.uploader_id and not permissions & MANAGE:
        raise HTTPException(404, "资料不存在或不可见")
    return permissions


def is_public(db: Session, doc: Document) -> bool:
    return (
        db.scalar(public_documents(db).with_only_columns(Document.id).where(Document.id == doc.id))
        is not None
    )


def describe(
    db: Session, doc: Document, *, private: bool = False, star_count: int | None = None
) -> dict[str, Any]:
    course = db.get(Course, doc.course_id)
    kind = db.get(ResourceType, doc.resource_type_id)
    uploader = db.get(User, doc.uploader_id)
    result = {
        "id": str(doc.id),
        "title": doc.title,
        "course_id": str(doc.course_id),
        "course_name": course.name if course else "",
        "resource_type_id": str(doc.resource_type_id),
        "resource_type_name": kind.name if kind else "",
        "year": doc.year,
        "description": doc.description,
        "tags": doc.tags,
        "keywords": doc.keywords,
        "star_count": star_count
        if star_count is not None
        else db.scalar(
            select(func.count()).select_from(DocumentStar).where(DocumentStar.document_id == doc.id)
        )
        or 0,
        "uploader_id": str(doc.uploader_id),
        "uploader_name": uploader.display_name if uploader else "",
        "filename": doc.filename,
        "file_type": doc.file_type,
        "mime_type": doc.detected_mime,
        "size_bytes": doc.size_bytes,
        "status": doc.status,
        "created_at": doc.created_at.isoformat(),
        "updated_at": doc.updated_at.isoformat(),
    }
    if private:
        result.update(
            {
                "processing_stage": doc.processing_stage,
                "failed_stage": doc.failed_stage,
                "error_code": doc.error_code,
                "error_message": doc.error_message,
                "attempt": doc.attempt,
                "retryable": doc.status == "FAILED"
                and doc.object_key is not None
                and doc.sha256 is not None
                and doc.attempt < get_settings().processing_max_attempts,
                "review_reason": doc.review_reason,
                "reviewed_at": doc.reviewed_at.isoformat() if doc.reviewed_at else None,
            }
        )
    return result


def list_page(
    db: Session, stmt: Select[tuple[Document]], offset: int, limit: int, *, private: bool = False
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Document.created_at.desc(), Document.id).offset(offset).limit(limit)
    )
    return {"items": [describe(db, row, private=private) for row in rows], "total": total}


def enqueue(db: Session, doc: Document) -> None:
    doc.attempt += 1
    doc.status = "PROCESSING"
    doc.processing_stage = "VALIDATE"
    doc.failed_stage = doc.error_code = doc.error_message = None
    db.add(ProcessingJob(document_id=doc.id, attempt=doc.attempt))


def wake(redis: Redis) -> None:
    try:
        pipe = redis.pipeline()
        pipe.lpush("campus:processing:wake", "1")
        pipe.ltrim("campus:processing:wake", 0, 99)
        pipe.execute()
    except RedisError:
        # Jobs are durable database rows. Worker polling recovers a lost notification.
        pass
