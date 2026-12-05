import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.documents.models import Document, DocumentChunk, DocumentSection
from app.documents.service import authorize_private, get_document, is_public
from app.models import User
from app.permissions import require_permission
from app.reader.schemas import Geometry, ReaderLocation, TextRange


def readable(db: Session, document_id: uuid.UUID, user: User) -> Document:
    require_permission(db, user.id, "document.view")
    doc = get_document(db, document_id)
    if not is_public(db, doc):
        authorize_private(db, doc, user)
    if doc.processing_stage != "READY":
        raise HTTPException(409, "资料尚未处理完成")
    return doc


def validate_location(db: Session, doc: Document, anchor: ReaderLocation) -> ReaderLocation:
    if anchor.document_id != doc.id:
        raise HTTPException(422, "位置与资料不匹配")
    if anchor.file_hash and anchor.file_hash != doc.sha256:
        raise HTTPException(409, "文件已变化，请重新定位")
    page = db.scalar(
        select(DocumentSection).where(
            DocumentSection.document_id == doc.id, DocumentSection.page_number == anchor.page_number
        )
    )
    if page is None:
        raise HTTPException(422, "页码不存在")
    if anchor.location.section_id and anchor.location.section_id != page.id:
        raise HTTPException(422, "章节与页码不匹配")
    if anchor.chunk_id:
        chunk = db.get(DocumentChunk, anchor.chunk_id)
        if not chunk or chunk.document_id != doc.id or chunk.page_number != anchor.page_number:
            raise HTTPException(422, "分块与资料或页码不匹配")
    if anchor.text_range and anchor.text_range.source == "section_text":
        span = anchor.text_range
        value = page.text_content
        if span.unit == "utf16":
            encoded = value.encode("utf-16-le")
            try:
                selected = encoded[span.start * 2 : span.end * 2].decode("utf-16-le")
            except UnicodeError:
                raise HTTPException(422, "文字范围无效") from None
            length = len(encoded) // 2
        else:
            selected, length = value[span.start : span.end], len(value)
        if span.end > length or selected != anchor.quote:
            raise HTTPException(422, "文字范围与原文不匹配")
    return anchor.model_copy(
        update={
            "file_hash": doc.sha256,
            "location": anchor.location.model_copy(update={"section_id": page.id}),
        }
    )


def chunk_location(db: Session, doc: Document, chunk_id: uuid.UUID) -> dict[str, Any]:
    row = db.execute(
        select(DocumentChunk, DocumentSection.title)
        .join(DocumentSection, DocumentChunk.section_id == DocumentSection.id)
        .where(DocumentChunk.id == chunk_id, DocumentChunk.document_id == doc.id)
    ).first()
    if not row:
        raise HTTPException(404, "定位内容已变化或不存在，请重新搜索")
    chunk, title = row
    anchor = None
    if chunk.page_number:
        anchor = ReaderLocation(
            document_id=doc.id,
            page_number=chunk.page_number,
            chunk_id=chunk.id,
            text_range=TextRange(
                start=chunk.start_offset,
                end=chunk.end_offset,
                source="section_text",
                unit="codepoint",
            ),
            location=Geometry(section_id=chunk.section_id),
            quote=chunk.text_content,
            file_hash=doc.sha256,
        ).model_dump(mode="json")
    return {
        "chunk_id": str(chunk.id),
        "section_id": str(chunk.section_id),
        "title": title,
        "page_number": chunk.page_number,
        "text": chunk.text_content,
        "start_offset": chunk.start_offset,
        "end_offset": chunk.end_offset,
        "anchor": anchor,
    }


def page_count(db: Session, doc_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.max(DocumentSection.page_number)).where(
                DocumentSection.document_id == doc_id
            )
        )
        or 0
    )
