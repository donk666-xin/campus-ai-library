"""Durable PostgreSQL jobs, Redis wakeups and one isolated child process per file."""

import os
import signal
import subprocess
import sys
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from redis.exceptions import RedisError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_engine
from app.dependencies import get_redis
from app.documents.models import Document, DocumentChunk, DocumentSection, ProcessingJob
from app.documents.parsing import chunks, parse_file
from app.documents.service import now
from app.documents.storage import ObjectStorage, StorageError, get_storage
from app.documents.validation import ProcessingError, validate_file

Factory = Callable[[], Session]


def session_factory() -> Session:
    return Session(get_engine())


def load_run(db: Session, job_id: uuid.UUID, token: uuid.UUID) -> tuple[Document, ProcessingJob]:
    doc = db.scalar(
        select(Document)
        .join(ProcessingJob, ProcessingJob.document_id == Document.id)
        .where(ProcessingJob.id == job_id)
        .with_for_update(of=Document)
    )
    job = db.get(ProcessingJob, job_id, with_for_update=True)
    if (
        doc is None
        or job is None
        or doc.deleted_at
        or job.status != "RUNNING"
        or job.lease_token != token
        or doc.attempt != job.attempt
    ):
        raise ProcessingError("STALE_JOB", "任务已取消或已被替换")
    return doc, job


def claim(factory: Factory, settings: Settings) -> tuple[uuid.UUID, uuid.UUID] | None:
    with factory() as db, db.begin():
        job = db.scalar(
            select(ProcessingJob)
            .join(Document, ProcessingJob.document_id == Document.id)
            .where(
                ProcessingJob.status == "QUEUED",
                Document.deleted_at.is_(None),
                Document.status == "PROCESSING",
            )
            .order_by(ProcessingJob.created_at, ProcessingJob.id)
            .with_for_update(of=Document, skip_locked=True)
            .limit(1)
        )
        if job is None:
            return None
        job.status, job.lease_token = "RUNNING", uuid.uuid4()
        job.lease_expires_at = now() + timedelta(seconds=settings.processing_timeout_seconds + 60)
        return job.id, job.lease_token


def fail(factory: Factory, job_id: uuid.UUID, token: uuid.UUID, code: str, message: str) -> None:
    with factory() as db, db.begin():
        try:
            doc, job = load_run(db, job_id, token)
        except ProcessingError:
            return
        doc.status, doc.failed_stage = "FAILED", job.stage
        doc.error_code, doc.error_message = code, message
        job.status, job.error_code, job.error_message, job.finished_at = (
            "FAILED",
            code,
            message,
            now(),
        )
        record_audit(
            db,
            None,
            "document.processing.failed",
            str(doc.id),
            str(uuid.uuid4()),
            {"attempt": job.attempt, "stage": job.stage, "code": code},
        )


def recover(factory: Factory) -> None:
    with factory() as db, db.begin():
        jobs = db.scalars(
            select(ProcessingJob)
            .join(Document, ProcessingJob.document_id == Document.id)
            .where(ProcessingJob.status == "RUNNING", ProcessingJob.lease_expires_at < now())
            .with_for_update(of=Document, skip_locked=True)
        ).all()
        for job in jobs:
            doc = db.get(Document, job.document_id)
            if doc is not None and doc.deleted_at is None:
                doc.status, doc.failed_stage = "FAILED", job.stage
                doc.error_code, doc.error_message = "WORKER_LOST", "处理进程已中断，可以重试"
                job.status, job.error_code, job.error_message, job.finished_at = (
                    "FAILED",
                    "WORKER_LOST",
                    doc.error_message,
                    now(),
                )
                record_audit(
                    db,
                    None,
                    "document.processing.failed",
                    str(doc.id),
                    str(uuid.uuid4()),
                    {"stage": job.stage, "code": "WORKER_LOST"},
                )
        for doc in db.scalars(
            select(Document)
            .where(
                Document.status == "UPLOADING",
                Document.upload_expires_at < now(),
                Document.deleted_at.is_(None),
            )
            .with_for_update(skip_locked=True)
        ):
            doc.status, doc.failed_stage, doc.error_code, doc.error_message = (
                "FAILED",
                "UPLOAD",
                "UPLOAD_EXPIRED",
                "上传已超时，请重新上传",
            )
            record_audit(
                db,
                None,
                "document.upload.failed",
                str(doc.id),
                str(uuid.uuid4()),
                {"stage": "UPLOAD", "code": "UPLOAD_EXPIRED"},
            )


def run_pipeline(
    job_id: uuid.UUID,
    token: uuid.UUID,
    *,
    factory: Factory = session_factory,
    store: ObjectStorage | None = None,
    settings: Settings | None = None,
) -> None:
    config = settings or get_settings()

    def stage(name: str) -> None:
        with factory() as db, db.begin():
            doc, job = load_run(db, job_id, token)
            doc.processing_stage, job.stage = name, name

    try:
        store = store or get_storage()
        with factory() as db:
            doc, _ = load_run(db, job_id, token)
            source, kind, digest = doc.object_key, doc.file_type, doc.sha256
        if not source or not digest:
            raise ProcessingError("MISSING_FILE", "任务缺少已上传文件")
        stage("VALIDATE")
        with TemporaryDirectory(prefix="campus-process-") as folder:
            path = Path(folder) / "source"
            store.get_file(source, path)
            mime = validate_file(path, kind, digest, config.upload_max_bytes)
            stage("STORE")
            target = f"library/{digest[:2]}/{digest}"
            store.copy(source, target, mime)
            with factory() as db, db.begin():
                doc, _ = load_run(db, job_id, token)
                doc.object_key, doc.detected_mime = target, mime
            stage("PARSE")
            sections = parse_file(path, kind, config, lambda: stage("OCR"))
            stage("EXTRACT_TEXT")
            stage("STRUCTURE")
            stage("CHUNK")
            with factory() as db, db.begin():
                doc, job = load_run(db, job_id, token)
                db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
                db.execute(delete(DocumentSection).where(DocumentSection.document_id == doc.id))
                ordinal = 0
                for index, section in enumerate(sections):
                    row = DocumentSection(
                        document_id=doc.id,
                        ordinal=index,
                        title=section.title,
                        page_number=section.page,
                        kind=section.kind,
                        text_content=section.text,
                    )
                    db.add(row)
                    db.flush()
                    for start, end, text_content in chunks(section.text):
                        db.add(
                            DocumentChunk(
                                document_id=doc.id,
                                section_id=row.id,
                                ordinal=ordinal,
                                page_number=section.page,
                                start_offset=start,
                                end_offset=end,
                                text_content=text_content,
                            )
                        )
                        ordinal += 1
                if not ordinal:
                    raise ProcessingError("EMPTY_TEXT", "没有可以建立分块的文本")
                doc.status, doc.processing_stage = "PENDING_REVIEW", "READY"
                from app.research.worker import enqueue as enqueue_embedding

                enqueue_embedding(db, doc.id)
                doc.failed_stage = doc.error_code = doc.error_message = None
                job.status, job.stage, job.finished_at = "SUCCEEDED", "READY", now()
                record_audit(
                    db,
                    None,
                    "document.processing.ready",
                    str(doc.id),
                    str(uuid.uuid4()),
                    {"attempt": job.attempt, "sections": len(sections), "chunks": ordinal},
                )
            if source != target:
                try:
                    store.delete(source)
                except StorageError:
                    pass
    except ProcessingError as error:
        if error.code != "STALE_JOB":
            fail(factory, job_id, token, error.code, error.message)
    except StorageError:
        fail(factory, job_id, token, "STORAGE_FAILED", "文件存储暂时不可用，可以重试")
    except Exception:
        # Never put parser stderr, paths, credentials or document contents in errors/logs.
        fail(factory, job_id, token, "PROCESSING_FAILED", "文件处理失败，请检查文件或联系管理员")


def run_child(job_id: uuid.UUID, token: uuid.UUID, settings: Settings) -> None:
    process = subprocess.Popen(
        [sys.executable, "-m", "app.documents.worker", "--job", str(job_id), str(token)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    try:
        result = process.wait(timeout=settings.processing_timeout_seconds)
        if result:
            fail(session_factory, job_id, token, "WORKER_EXIT", "处理进程异常退出，可以重试")
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            cast(Any, os).killpg(process.pid, cast(Any, signal).SIGKILL)
        else:
            process.kill()
        process.wait()
        fail(session_factory, job_id, token, "PROCESSING_TIMEOUT", "处理任务超过时间限制")


def main() -> None:
    config = get_settings()
    if len(sys.argv) == 4 and sys.argv[1] == "--job":
        if os.name != "nt":
            import resource

            cast(Any, resource).setrlimit(cast(Any, resource).RLIMIT_AS, (1024**3, 1024**3))
        run_pipeline(uuid.UUID(sys.argv[2]), uuid.UUID(sys.argv[3]))
        return
    # Scan before each wait: missing Redis wakeups cannot strand committed jobs.
    while True:
        recover(session_factory)
        current = claim(session_factory, config)
        if current:
            run_child(*current, config)
        from app.research.worker import run_one

        if run_one(session_factory) or current:
            continue
        try:
            get_redis().blpop("campus:processing:wake", timeout=config.worker_poll_seconds)
        except RedisError:
            import time

            time.sleep(config.worker_poll_seconds)


if __name__ == "__main__":
    main()
