import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.documents.models import DocumentStar
from app.documents.service import get_document, is_public
from app.permissions import require_permission


def star_state(db: Session, document_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any]:
    row = db.execute(
        select(
            func.count(),
            func.count().filter(DocumentStar.user_id == user_id),
        ).where(DocumentStar.document_id == document_id)
    ).one()
    return {"star_count": row[0], "starred": bool(row[1])}


def set_star(
    db: Session, document_id: uuid.UUID, user_id: uuid.UUID, enabled: bool, request_id: str
) -> dict[str, Any]:
    if enabled:
        require_permission(db, user_id, "document.view")
        doc = get_document(db, document_id, lock=True)
        if not is_public(db, doc):
            raise HTTPException(404, "资料不存在或不可见")
        changed = db.scalar(
            insert(DocumentStar)
            .values(
                user_id=user_id,
                document_id=document_id,
            )
            .on_conflict_do_nothing()
            .returning(DocumentStar.document_id)
        )
    else:
        # Users may remove their own bookmark after a resource becomes unavailable.
        changed = db.scalar(
            delete(DocumentStar)
            .where(
                DocumentStar.user_id == user_id,
                DocumentStar.document_id == document_id,
            )
            .returning(DocumentStar.document_id)
        )
    if changed:
        record_audit(
            db,
            user_id,
            "document.star" if enabled else "document.unstar",
            str(document_id),
            request_id,
        )
    if not enabled:
        return {"starred": False}
    return star_state(db, document_id, user_id)
