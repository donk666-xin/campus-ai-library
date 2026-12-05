import re
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select

from app.audit import record_audit
from app.dependencies import DB, Auth
from app.documents.models import DocumentSection
from app.documents.service import describe
from app.reader.models import ReadingEntry
from app.reader.schemas import EntryInput, EntryPatch
from app.reader.service import chunk_location, page_count, readable, validate_location
from app.search.service import contains, snippet

router = APIRouter(prefix="/api/v1", tags=["reader"])


def output(entry: ReadingEntry) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "kind": entry.kind,
        "anchor": entry.anchor,
        "content": entry.content,
        "color": entry.color,
        "version": entry.version,
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
    }


@router.get("/documents/{doc_id}/reader")
def info(doc_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    doc = readable(db, doc_id, auth.user)
    return {
        "document": describe(db, doc),
        "page_count": page_count(db, doc.id),
        "file_hash": doc.sha256,
    }


@router.get("/documents/{doc_id}/reader/pages/{page}")
def page_text(doc_id: uuid.UUID, page: int, auth: Auth, db: DB) -> dict[str, Any]:
    readable(db, doc_id, auth.user)
    section = db.scalar(
        select(DocumentSection).where(
            DocumentSection.document_id == doc_id, DocumentSection.page_number == page
        )
    )
    if not section:
        raise HTTPException(404, "页码不存在")
    return {"section_id": str(section.id), "page_number": page, "text": section.text_content}


@router.get("/documents/{doc_id}/reader/search")
def find_text(
    doc_id: uuid.UUID,
    auth: Auth,
    db: DB,
    q: str = Query(min_length=1, max_length=100),
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=50),
) -> dict[str, Any]:
    doc = readable(db, doc_id, auth.user)
    query = q.strip().lower()
    if not query:
        return {"items": [], "has_more": False}
    rows = db.scalars(
        select(DocumentSection)
        .where(
            DocumentSection.document_id == doc.id,
            DocumentSection.page_number.is_not(None),
            contains(func.lower(DocumentSection.text_content), query),
        )
        .order_by(DocumentSection.ordinal)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    items = []
    for row in rows[:limit]:
        match = re.search(re.escape(q.strip()), row.text_content, re.IGNORECASE)
        if match is None:
            continue
        start, end = match.span()
        quote = row.text_content[start:end]
        items.append(
            {
                "page_number": row.page_number,
                "snippet": snippet(row.text_content, [query]),
                "anchor": {
                    "document_id": str(doc.id),
                    "page_number": row.page_number,
                    "chunk_id": None,
                    "text_range": {
                        "start": start,
                        "end": start + len(quote),
                        "source": "section_text",
                        "unit": "codepoint",
                    },
                    "location": {
                        "version": 1,
                        "coordinate_space": "normalized_page",
                        "section_id": str(row.id),
                        "rects": [],
                    },
                    "quote": quote,
                    "file_hash": doc.sha256,
                },
            }
        )
    return {"items": items, "has_more": len(rows) > limit}


@router.get("/documents/{doc_id}/reader/location/{chunk_id}")
def locate(doc_id: uuid.UUID, chunk_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    return chunk_location(db, readable(db, doc_id, auth.user), chunk_id)


@router.get("/documents/{doc_id}/reader/entries")
def entries(
    doc_id: uuid.UUID,
    auth: Auth,
    db: DB,
    page: int | None = Query(None, ge=1),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    readable(db, doc_id, auth.user)
    stmt = select(ReadingEntry).where(
        ReadingEntry.user_id == auth.user.id, ReadingEntry.document_id == doc_id
    )
    if page:
        stmt = stmt.where(ReadingEntry.page_number == page)
    rows = db.scalars(
        stmt.order_by(ReadingEntry.created_at, ReadingEntry.id).offset(offset).limit(limit + 1)
    ).all()
    return {"items": [output(row) for row in rows[:limit]], "has_more": len(rows) > limit}


@router.post("/documents/{doc_id}/reader/entries", status_code=201)
def add(
    doc_id: uuid.UUID, data: EntryInput, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    doc = readable(db, doc_id, auth.user)
    anchor = validate_location(db, doc, data.anchor)
    entry = ReadingEntry(
        user_id=auth.user.id,
        document_id=doc.id,
        page_number=anchor.page_number,
        kind=data.kind,
        anchor=anchor.model_dump(mode="json"),
        content=data.content,
        color=data.color,
    )
    db.add(entry)
    db.flush()
    record_audit(
        db,
        auth.user.id,
        "reader.entry.create",
        str(entry.id),
        request.state.request_id,
        {"document_id": str(doc.id), "kind": entry.kind},
    )
    return output(entry)


def own_entry(db: DB, entry_id: uuid.UUID, auth: Auth) -> ReadingEntry:
    entry = db.scalar(
        select(ReadingEntry)
        .where(ReadingEntry.id == entry_id, ReadingEntry.user_id == auth.user.id)
        .with_for_update()
    )
    if not entry:
        raise HTTPException(404, "笔记或标注不存在")
    readable(db, entry.document_id, auth.user)
    return entry


@router.patch("/reader/entries/{entry_id}")
def update(
    entry_id: uuid.UUID, data: EntryPatch, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    entry = own_entry(db, entry_id, auth)
    if entry.version != data.version:
        raise HTTPException(409, "笔记已在其他页面更新，请刷新后再编辑")
    if data.content is not None:
        if entry.kind != "HIGHLIGHT" and not data.content.strip():
            raise HTTPException(422, "内容不能为空")
        entry.content = data.content.strip()
    if data.color is not None:
        entry.color = data.color
    entry.version += 1
    db.flush()
    record_audit(db, auth.user.id, "reader.entry.update", str(entry.id), request.state.request_id)
    return output(entry)


@router.delete("/reader/entries/{entry_id}", status_code=204)
def remove(
    entry_id: uuid.UUID, auth: Auth, db: DB, request: Request, version: int = Query(ge=1)
) -> None:
    entry = own_entry(db, entry_id, auth)
    if entry.version != version:
        raise HTTPException(409, "笔记已更新，请刷新后操作")
    db.delete(entry)
    record_audit(db, auth.user.id, "reader.entry.delete", str(entry.id), request.state.request_id)
