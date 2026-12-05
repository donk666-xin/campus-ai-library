import asyncio
import hashlib
import uuid
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import record_audit
from app.dependencies import DB, Auth, Config, RedisDep, UploadAuth, authenticate
from app.documents import service as svc
from app.documents.models import STATES, Document, DocumentSection, ProcessingJob
from app.documents.schemas import MetadataInput, ReviewInput, UploadInput
from app.documents.storage import ObjectStorage, StorageError, get_storage
from app.documents.validation import MIMES, ProcessingError, extension, validate_declared
from app.permissions import effective_permissions, require_permission
from app.reader.ranges import byte_range

router = APIRouter(prefix="/api/v1", tags=["documents"])
Storage = Annotated[ObjectStorage, Depends(get_storage)]


@router.get("/documents/upload-options")
def upload_options(auth: Auth, db: DB, config: Config) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.upload")
    return {"max_bytes": config.upload_max_bytes, "extensions": list(MIMES)}


@router.post("/documents/uploads", status_code=201)
def begin_upload(
    data: UploadInput, auth: Auth, db: DB, config: Config, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.upload")
    svc.check_taxonomy(db, data.course_id, data.resource_type_id)
    try:
        kind = extension(data.filename)
        validate_declared(kind, data.mime_type)
    except ProcessingError as error:
        raise HTTPException(422, error.message) from None
    pending = db.scalars(
        select(Document.id).where(
            Document.uploader_id == auth.user.id,
            Document.status.in_(["UPLOADING", "PROCESSING"]),
            Document.deleted_at.is_(None),
        )
    ).all()
    if len(pending) >= 5:
        raise HTTPException(429, "请等待已有上传处理完成，最多同时处理 5 份资料")
    doc = Document(
        title=Path(data.filename).stem[:200],
        filename=data.filename,
        file_type=kind,
        declared_mime=data.mime_type,
        course_id=data.course_id,
        resource_type_id=data.resource_type_id,
        year=data.year,
        description=data.description,
        uploader_id=auth.user.id,
        upload_expires_at=svc.now() + timedelta(seconds=config.upload_timeout_seconds),
    )
    db.add(doc)
    db.flush()
    record_audit(db, auth.user.id, "document.upload.begin", str(doc.id), request.state.request_id)
    return svc.describe(db, doc, private=True)


@router.put("/documents/uploads/{doc_id}/content", status_code=202)
async def upload_content(
    doc_id: uuid.UUID, request: Request, auth: UploadAuth, db: DB, config: Config, redis: RedisDep
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.upload")
    actor_id = auth.user.id
    doc = svc.get_document(db, doc_id, lock=True)
    if doc.uploader_id != actor_id:
        raise HTTPException(404, "上传不存在")
    if (
        doc.status != "UPLOADING"
        or doc.upload_nonce is not None
        or doc.upload_expires_at <= svc.now()
    ):
        raise HTTPException(409, "上传已开始、已过期或已结束，请创建新上传")
    try:
        validate_declared(
            doc.file_type, request.headers.get("content-type", "application/octet-stream")
        )
    except ProcessingError as error:
        raise HTTPException(422, error.message) from None
    nonce = uuid.uuid4()
    doc.upload_nonce = nonce
    key = f"uploads/{doc_id}/{nonce}"
    db.commit()  # Release row transaction before streaming, no security lock held.
    store: ObjectStorage | None = None
    stored = False
    try:
        store = get_storage()
        digest = hashlib.sha256()
        size = 0
        with TemporaryDirectory(prefix="campus-upload-") as folder:
            path = Path(folder) / "source"
            with path.open("wb") as file:
                async with asyncio.timeout(config.upload_timeout_seconds):
                    async for data in request.stream():
                        size += len(data)
                        if size > config.upload_max_bytes:
                            raise ProcessingError("FILE_SIZE_LIMIT", "文件超过大小限制")
                        digest.update(data)
                        await asyncio.to_thread(file.write, data)
            if not size:
                raise ProcessingError("EMPTY_FILE", "不能上传空文件")
            await asyncio.to_thread(store.put_file, key, path, "application/octet-stream")
            stored = True
        current = authenticate(request, db, config)
        require_permission(db, current.user.id, "document.upload")
        doc = svc.get_document(db, doc_id, lock=True)
        if doc.status != "UPLOADING" or doc.upload_nonce != nonce:
            raise HTTPException(409, "上传状态已变化")
        doc.object_key, doc.sha256, doc.size_bytes = key, digest.hexdigest(), size
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise ProcessingError("DUPLICATE_FILE", "文件已存在，请勿重复上传") from None
        svc.enqueue(db, doc)
        record_audit(
            db,
            actor_id,
            "document.upload.complete",
            str(doc_id),
            request.state.request_id,
            {"size_bytes": size, "sha256": digest.hexdigest()},
        )
        result = svc.describe(db, doc, private=True)
        db.commit()  # Durable job exists before waking a worker.
        svc.wake(redis)
        return result
    except Exception as error:
        db.rollback()
        if stored and store is not None:
            try:
                await asyncio.to_thread(store.delete, key)
            except StorageError:
                pass  # Retained privately; operator orphan cleanup compares database references.
        failed_doc = db.get(Document, doc_id)
        if failed_doc and failed_doc.status == "UPLOADING" and failed_doc.upload_nonce == nonce:
            failed_doc.status, failed_doc.failed_stage = "FAILED", "UPLOAD"
            failed_doc.error_code = (
                error.code if isinstance(error, ProcessingError) else "UPLOAD_FAILED"
            )
            failed_doc.error_message = (
                error.message if isinstance(error, ProcessingError) else "上传失败，请创建新上传"
            )
            record_audit(
                db,
                actor_id,
                "document.upload.failed",
                str(doc_id),
                request.state.request_id,
                {"stage": "UPLOAD", "code": failed_doc.error_code},
            )
            db.commit()
        if isinstance(error, HTTPException):
            raise
        if isinstance(error, ProcessingError):
            raise HTTPException(
                409
                if error.code == "DUPLICATE_FILE"
                else 413
                if error.code == "FILE_SIZE_LIMIT"
                else 422,
                error.message,
            ) from None
        raise HTTPException(503, "上传服务暂时不可用，请重新上传") from None


@router.get("/documents")
def library(
    db: DB,
    course_id: uuid.UUID | None = None,
    resource_type_id: uuid.UUID | None = None,
    year: int | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    stmt = svc.public_documents(db)
    if course_id:
        stmt = stmt.where(Document.course_id == course_id)
    if resource_type_id:
        stmt = stmt.where(Document.resource_type_id == resource_type_id)
    if year:
        stmt = stmt.where(Document.year == year)
    return svc.list_page(db, stmt, offset, limit)


@router.get("/users/me/documents")
def my_documents(
    auth: Auth, db: DB, offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=100)
) -> dict[str, Any]:
    return svc.list_page(
        db,
        select(Document).where(Document.uploader_id == auth.user.id, Document.deleted_at.is_(None)),
        offset,
        limit,
        private=True,
    )


@router.get("/admin/documents")
def review_list(
    auth: Auth,
    db: DB,
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    if not effective_permissions(db, auth.user.id) & svc.MANAGE:
        raise HTTPException(403, "没有资料管理权限")
    stmt = select(Document).where(Document.deleted_at.is_(None))
    if status:
        if status not in STATES:
            raise HTTPException(422, "资料状态不正确")
        stmt = stmt.where(Document.status == status)
    return svc.list_page(db, stmt, offset, limit, private=True)


@router.get("/documents/{doc_id}")
def public_detail(doc_id: uuid.UUID, db: DB) -> dict[str, Any]:
    doc = db.scalar(svc.public_documents(db).where(Document.id == doc_id))
    if doc is None:
        raise HTTPException(404, "资料不存在或不可见")
    return svc.describe(db, doc)


@router.get("/documents/{doc_id}/manage")
def private_detail(doc_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    doc = svc.get_document(db, doc_id)
    permissions = svc.authorize_private(db, doc, auth.user)
    result = svc.describe(db, doc, private=True)
    result["retryable"] = result["retryable"] and bool(
        permissions & svc.MANAGE
        or (doc.uploader_id == auth.user.id and "document.upload" in permissions)
    )
    return {
        **result,
        "can_edit": "document.edit_all" in permissions
        or (doc.uploader_id == auth.user.id and "document.edit_own" in permissions),
        "can_review": "document.approve" in permissions,
        "can_delete": "document.delete_all" in permissions
        or (doc.uploader_id == auth.user.id and "document.delete_own" in permissions),
    }


@router.get("/documents/{doc_id}/preview")
def preview(
    doc_id: uuid.UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=50),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    doc = svc.get_document(db, doc_id)
    if not svc.is_public(db, doc):
        svc.authorize_private(db, doc, auth.user)
    rows = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == doc_id)
        .order_by(DocumentSection.ordinal)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "title": row.title,
                "page_number": row.page_number,
                "kind": row.kind,
                "text": row.text_content[:20000],
            }
            for row in rows[:limit]
        ],
        "has_more": len(rows) > limit,
    }


@router.get("/documents/{doc_id}/file")
def file_content(
    doc_id: uuid.UUID, auth: Auth, db: DB, store: Storage, request: Request, download: bool = True
) -> StreamingResponse:
    require_permission(db, auth.user.id, "document.download" if download else "document.view")
    doc = svc.get_document(db, doc_id)
    if not svc.is_public(db, doc):
        svc.authorize_private(db, doc, auth.user)
    if doc.processing_stage != "READY" or not doc.object_key or not doc.detected_mime:
        raise HTTPException(409, "文件尚未通过处理验证")
    if not download and doc.file_type not in {
        "pdf",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "bmp",
        "tif",
        "tiff",
    }:
        raise HTTPException(422, "该格式请使用下载或提取文本预览")
    selected_range = byte_range(request.headers.get("range"), doc.size_bytes)
    try:
        stream = (
            store.stream_range(doc.object_key, *selected_range)
            if selected_range
            else store.stream(doc.object_key)
        )
    except StorageError:
        raise HTTPException(503, "文件存储暂时不可用") from None
    record_audit(
        db,
        auth.user.id,
        "document.download" if download else "document.preview",
        str(doc_id),
        request.state.request_id,
    )
    return StreamingResponse(
        stream,
        status_code=206 if selected_range else 200,
        media_type=doc.detected_mime,
        headers={
            "Content-Disposition": (
                f"{'attachment' if download else 'inline'}; "
                f"filename*=UTF-8''{quote(doc.filename, safe='')}"
            ),
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "bytes",
            "Content-Length": str(
                selected_range[1] - selected_range[0] + 1 if selected_range else doc.size_bytes
            ),
            **(
                {"Content-Range": f"bytes {selected_range[0]}-{selected_range[1]}/{doc.size_bytes}"}
                if selected_range
                else {}
            ),
        },
    )


@router.patch("/documents/{doc_id}")
def edit_metadata(
    doc_id: uuid.UUID, data: MetadataInput, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    doc = svc.get_document(db, doc_id, lock=True)
    permissions = svc.authorize_private(db, doc, auth.user)
    if "document.edit_all" not in permissions and not (
        doc.uploader_id == auth.user.id and "document.edit_own" in permissions
    ):
        raise HTTPException(403, "没有编辑权限")
    if doc.status in {"UPLOADING", "PROCESSING"}:
        raise HTTPException(409, "处理期间不能修改资料")
    svc.check_taxonomy(
        db, data.course_id or doc.course_id, data.resource_type_id or doc.resource_type_id
    )
    before = svc.describe(db, doc, private=True)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(doc, key, value)
    if doc.status in {"PUBLISHED", "REJECTED"}:
        doc.status = "PENDING_REVIEW"
        doc.reviewer_id = doc.reviewed_at = doc.review_reason = None
    db.flush()
    after = svc.describe(db, doc, private=True)
    record_audit(
        db,
        auth.user.id,
        "document.metadata.update",
        str(doc_id),
        request.state.request_id,
        {"before": before, "after": after},
    )
    return after


@router.post("/documents/{doc_id}/review")
def review(
    doc_id: uuid.UUID, data: ReviewInput, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.approve")
    doc = svc.get_document(db, doc_id, lock=True)
    if doc.status != "PENDING_REVIEW" or doc.processing_stage != "READY":
        raise HTTPException(409, "只有处理完成且待审核的资料可以审核")
    svc.check_taxonomy(db, doc.course_id, doc.resource_type_id)
    doc.status = "PUBLISHED" if data.decision == "approve" else "REJECTED"
    doc.reviewer_id, doc.reviewed_at, doc.review_reason = (
        auth.user.id,
        svc.now(),
        data.reason or None,
    )
    db.flush()
    record_audit(
        db,
        auth.user.id,
        f"document.review.{data.decision}",
        str(doc_id),
        request.state.request_id,
        {"reason": data.reason},
    )
    return svc.describe(db, doc, private=True)


@router.post("/documents/{doc_id}/retry", status_code=202)
def retry(
    doc_id: uuid.UUID, auth: Auth, db: DB, config: Config, redis: RedisDep, request: Request
) -> dict[str, Any]:
    doc = svc.get_document(db, doc_id, lock=True)
    permissions = svc.authorize_private(db, doc, auth.user)
    if not (
        permissions & svc.MANAGE
        or (doc.uploader_id == auth.user.id and "document.upload" in permissions)
    ):
        raise HTTPException(403, "没有重试权限")
    if doc.status != "FAILED" or not doc.object_key or not doc.sha256:
        raise HTTPException(409, "该任务不能重试，请重新上传文件")
    if doc.attempt >= config.processing_max_attempts:
        raise HTTPException(409, "重试次数已达上限，请联系管理员")
    svc.enqueue(db, doc)
    record_audit(
        db,
        auth.user.id,
        "document.processing.retry",
        str(doc_id),
        request.state.request_id,
        {"attempt": doc.attempt},
    )
    result = svc.describe(db, doc, private=True)
    db.commit()
    svc.wake(redis)
    return result


@router.delete("/documents/{doc_id}", status_code=204)
def withdraw(doc_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> None:
    doc = svc.get_document(db, doc_id, lock=True)
    permissions = svc.authorize_private(db, doc, auth.user)
    if "document.delete_all" not in permissions and not (
        doc.uploader_id == auth.user.id and "document.delete_own" in permissions
    ):
        raise HTTPException(403, "没有删除权限")
    doc.deleted_at = svc.now()
    for job in db.scalars(
        select(ProcessingJob).where(
            ProcessingJob.document_id == doc_id, ProcessingJob.status.in_(["QUEUED", "RUNNING"])
        )
    ):
        job.status = "CANCELLED"
    record_audit(db, auth.user.id, "document.withdraw", str(doc_id), request.state.request_id)
