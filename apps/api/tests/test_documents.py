import hashlib
import io
import shutil
import uuid
from datetime import timedelta
from zipfile import ZipFile

import pytest
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.documents.models import Document, DocumentChunk, ProcessingJob
from app.documents.parsing import chunks, ocr_image, parse_file
from app.documents.service import now
from app.documents.storage import StorageError, get_storage
from app.documents.validation import MIMES, ProcessingError, validate_file
from app.documents.worker import claim, recover, run_pipeline
from app.models import AuditLog, UserPermission
from tests.conftest import login
from tests.test_taxonomy import create


class MemoryStorage:
    def __init__(self):
        self.objects = {}
        self.fail_read = False
        self.on_put = None

    def put_file(self, key, path, mime):
        self.objects[key] = path.read_bytes()
        if self.on_put:
            self.on_put()

    def get_file(self, key, path):
        if self.fail_read:
            raise StorageError("synthetic storage failure with secret content")
        path.write_bytes(self.objects[key])

    def copy(self, source, target, mime):
        self.objects[target] = self.objects[source]

    def delete(self, key):
        self.objects.pop(key, None)

    def stream(self, key):
        return iter([self.objects[key]])


@pytest.fixture
def storage(client, monkeypatch):
    storage = MemoryStorage()
    client.app.dependency_overrides[get_storage] = lambda: storage
    monkeypatch.setattr("app.documents.api.get_storage", lambda: storage)
    return storage


@pytest.fixture
def resource_fields(client, storage):
    login(client)
    school = create(client, "schools", "DEMO")
    course = create(client, "courses", "TEST101", school_id=school["id"])
    kind = client.get("/api/v1/resource-types").json()["items"][0]
    return {
        "filename": "学习资料.txt",
        "course_id": course["id"],
        "resource_type_id": kind["id"],
        "year": 2026,
        "description": "Optional description",
    }


def upload(client, fields, data=b"A useful learning document\n" * 100):
    begin = client.post("/api/v1/documents/uploads", json=fields)
    assert begin.status_code == 201, begin.text
    doc_id = begin.json()["id"]
    result = client.put(
        f"/api/v1/documents/uploads/{doc_id}/content",
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert result.status_code == 202, result.text
    return doc_id


def process(db, storage):
    def factory():
        return Session(bind=db.get_bind(), join_transaction_mode="create_savepoint")

    current = claim(factory, get_settings())
    assert current
    run_pipeline(*current, factory=factory, store=storage)
    db.expire_all()
    return current, factory


def test_full_processing_review_publish_metadata_and_withdraw(client, db, resource_fields, storage):
    doc_id = upload(client, resource_fields)
    assert client.get("/api/v1/documents").json()["total"] == 0
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
    assert (
        client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "approve"}).status_code
        == 409
    )
    process(db, storage)
    detail = client.get(f"/api/v1/documents/{doc_id}/manage").json()
    assert detail["status"] == "PENDING_REVIEW" and detail["processing_stage"] == "READY"
    assert db.scalar(select(func.count()).select_from(DocumentChunk)) >= 2
    assert db.scalar(select(ProcessingJob.status)) == "SUCCEEDED"
    assert not any(key.startswith("uploads/") for key in storage.objects)
    preview = client.get(f"/api/v1/documents/{doc_id}/preview").json()
    assert "useful" in preview["items"][0]["text"]
    assert (
        client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "reject"}).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/review",
            json={"decision": "reject", "reason": "需要补充简介"},
        ).json()["status"]
        == "REJECTED"
    )
    assert client.get("/api/v1/documents").json()["total"] == 0
    assert (
        client.patch(
            f"/api/v1/documents/{doc_id}", json={"description": "Edited", "tags": ["学习", "学习"]}
        ).json()["status"]
        == "PENDING_REVIEW"
    )
    assert (
        client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "approve"}).json()[
            "status"
        ]
        == "PUBLISHED"
    )
    assert client.get("/api/v1/documents").json()["total"] == 1
    assert (
        client.get(f"/api/v1/documents?course_id={resource_fields['course_id']}").json()["total"]
        == 1
    )
    assert client.get(f"/api/v1/documents/{doc_id}/file").content.startswith(b"A useful")
    assert client.get(f"/api/v1/documents/{doc_id}/file?download=false").status_code == 422
    assert "object_key" not in detail and "sha256" not in detail
    assert (
        client.patch(f"/api/v1/documents/{doc_id}", json={"title": "Updated title"}).json()[
            "status"
        ]
        == "PENDING_REVIEW"
    )
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/v1/documents/{doc_id}/manage").status_code == 404
    assert "document.review.approve" in set(db.scalars(select(AuditLog.action)))


def test_upload_and_review_permission_matrix(client, resource_fields, accounts, db):
    client.post("/api/v1/auth/logout")
    for who, expected in [(None, 401), ("student", 403), ("admin", 403)]:
        if who:
            login(client, who)
        assert (
            client.post("/api/v1/documents/uploads", json=resource_fields).status_code == expected
        )
        assert client.get("/api/v1/documents/upload-options").status_code == expected
        assert client.get("/api/v1/admin/documents").status_code == expected
    db.add(
        UserPermission(
            user_id=accounts["student"].id, permission_code="document.upload", allowed=True
        )
    )
    db.commit()
    login(client, "student")
    doc_id = upload(client, resource_fields)
    assert client.get(f"/api/v1/documents/{doc_id}/manage").status_code == 200
    assert (
        client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "approve"}).status_code
        == 403
    )
    login(client, "other")
    for suffix in ["manage", "preview", "file"]:
        assert client.get(f"/api/v1/documents/{doc_id}/{suffix}").status_code == 404
    assert client.patch(f"/api/v1/documents/{doc_id}", json={"title": "stolen"}).status_code == 404
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 404


def test_revoke_upload_during_storage_before_finalize(
    client, resource_fields, storage, accounts, db
):
    grant = UserPermission(
        user_id=accounts["student"].id, permission_code="document.upload", allowed=True
    )
    db.add(grant)
    db.commit()
    login(client, "student")
    begin = client.post("/api/v1/documents/uploads", json=resource_fields).json()

    def revoke():
        grant.allowed = False
        db.commit()

    storage.on_put = revoke
    response = client.put(f"/api/v1/documents/uploads/{begin['id']}/content", content=b"valid text")
    assert response.status_code == 403
    assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 0
    assert not storage.objects


def test_limits_mime_empty_duplicate_and_single_transfer(
    client, db, resource_fields, storage, monkeypatch
):
    bad = {**resource_fields, "filename": "program.exe"}
    assert client.post("/api/v1/documents/uploads", json=bad).status_code == 422
    assert (
        client.post(
            "/api/v1/documents/uploads", json={**resource_fields, "mime_type": "application/pdf"}
        ).status_code
        == 422
    )
    begin = client.post("/api/v1/documents/uploads", json=resource_fields).json()
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 4)
    assert (
        client.put(f"/api/v1/documents/uploads/{begin['id']}/content", content=b"12345").status_code
        == 413
    )
    assert client.get(f"/api/v1/documents/{begin['id']}/manage").json()["failed_stage"] == "UPLOAD"
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 104857600)
    first = upload(client, resource_fields)
    duplicate = client.post("/api/v1/documents/uploads", json=resource_fields).json()
    response = client.put(
        f"/api/v1/documents/uploads/{duplicate['id']}/content",
        content=b"A useful learning document\n" * 100,
    )
    assert response.status_code == 409
    assert first not in response.text  # No private existing-resource identity leak.
    assert (
        client.put(f"/api/v1/documents/uploads/{first}/content", content=b"again").status_code
        == 409
    )
    assert client.post(f"/api/v1/documents/{duplicate['id']}/retry").status_code == 409
    empty = client.post("/api/v1/documents/uploads", json=resource_fields).json()
    assert (
        client.put(f"/api/v1/documents/uploads/{empty['id']}/content", content=b"").status_code
        == 422
    )
    assert db.scalar(select(func.count()).select_from(ProcessingJob)) == 1


def test_worker_failure_retry_leases_and_idempotency(client, db, resource_fields, storage):
    doc_id = upload(client, resource_fields)
    storage.fail_read = True
    (job_id, token), factory = process(db, storage)
    failed = client.get(f"/api/v1/documents/{doc_id}/manage").json()
    assert failed["status"] == "FAILED" and failed["failed_stage"] == "VALIDATE"
    assert "secret" not in failed["error_message"] and failed["retryable"]
    storage.fail_read = False
    assert client.post(f"/api/v1/documents/{doc_id}/retry").status_code == 202
    assert client.post(f"/api/v1/documents/{doc_id}/retry").status_code == 409
    process(db, storage)
    count = db.scalar(select(func.count()).select_from(DocumentChunk))
    run_pipeline(job_id, token, factory=factory, store=storage)
    assert db.scalar(select(func.count()).select_from(DocumentChunk)) == count
    assert client.get(f"/api/v1/documents/{doc_id}/manage").json()["attempt"] == 2


def test_expired_worker_and_upload_recovery(client, db, resource_fields, storage):
    upload(client, resource_fields)

    def factory():
        return Session(bind=db.get_bind(), join_transaction_mode="create_savepoint")

    job_id, _ = claim(factory, get_settings())
    db.expire_all()
    job = db.get(ProcessingJob, job_id)
    job.lease_expires_at = now() - timedelta(seconds=1)
    pending = client.post("/api/v1/documents/uploads", json=resource_fields).json()
    db.get(Document, uuid.UUID(pending["id"])).upload_expires_at = now() - timedelta(seconds=1)
    db.commit()
    recover(factory)
    db.expire_all()
    assert db.get(ProcessingJob, job_id).error_code == "WORKER_LOST"
    assert db.get(Document, uuid.UUID(pending["id"])).error_code == "UPLOAD_EXPIRED"


def test_masqueraded_file_fails_validate_and_audit_failure_rolls_back(
    client, db, resource_fields, storage, monkeypatch
):
    doc_id = upload(client, {**resource_fields, "filename": "fake.pdf"}, b"not a PDF")
    process(db, storage)
    result = client.get(f"/api/v1/documents/{doc_id}/manage").json()
    assert result["error_code"] == "MIME_MISMATCH" and result["failed_stage"] == "VALIDATE"

    def fail(*args, **kwargs):
        raise SQLAlchemyError("synthetic audit failure")

    monkeypatch.setattr("app.documents.api.record_audit", fail)
    assert (
        client.patch(f"/api/v1/documents/{doc_id}", json={"title": "rollback"}).status_code == 503
    )
    assert db.get(Document, uuid.UUID(doc_id)).title == "fake"


def office(kind):
    data = io.BytesIO()
    types = {
        "docx": "wordprocessingml.document",
        "pptx": "presentationml.presentation",
        "xlsx": "spreadsheetml.sheet",
    }
    part = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml", "xlsx": "xl/workbook.xml"}[
        kind
    ]
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types><Override ContentType="application/vnd.openxmlformats-officedocument.'
            f'{types[kind]}.main+xml"/></Types>',
        )
        if kind == "docx":
            archive.writestr(
                part, '<root xmlns:w="urn:test"><w:p><w:t>Office learning text</w:t></w:p></root>'
            )
        if kind == "pptx":
            archive.writestr(
                part, '<root xmlns:p="urn:p" xmlns:r="urn:r"><p:sldId r:id="r1"/></root>'
            )
            archive.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<Relationships><Relationship Id="r1" Target="slides/slide1.xml"/></Relationships>',
            )
            archive.writestr(
                "ppt/slides/slide1.xml", '<root xmlns:a="urn:test"><a:t>Slide learning</a:t></root>'
            )
        if kind == "xlsx":
            archive.writestr(
                part,
                '<root xmlns:s="urn:s" xmlns:r="urn:r"><s:sheet name="课程表" r:id="r1"/></root>',
            )
            archive.writestr(
                "xl/_rels/workbook.xml.rels",
                "<Relationships>"
                '<Relationship Id="r1" Target="worksheets/sheet1.xml"/>'
                "</Relationships>",
            )
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<root xmlns:s="urn:test"><s:row><s:c t="inlineStr"><s:is>'
                "<s:t>Spreadsheet learning</s:t></s:is></s:c></s:row></root>",
            )
    return data.getvalue()


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx", "txt", "md"])
def test_supported_text_parsers(kind, tmp_path):
    path = tmp_path / f"test.{kind}"
    path.write_bytes(
        office(kind) if kind in {"docx", "pptx", "xlsx"} else "学生学习资料\n# Notes".encode()
    )
    assert (
        validate_file(path, kind, hashlib.sha256(path.read_bytes()).hexdigest(), 104857600)
        == MIMES[kind]
    )
    sections = parse_file(path, kind, get_settings(), lambda: None)
    assert any(section.text.strip() for section in sections)


@pytest.mark.parametrize("kind", ["png", "jpg", "gif", "webp", "bmp", "tiff"])
def test_image_validation_and_ocr_pipeline(kind, tmp_path, monkeypatch):
    path = tmp_path / f"test.{kind}"
    Image.new("RGB", (100, 100), "white").save(path)
    validate_file(path, kind, hashlib.sha256(path.read_bytes()).hexdigest(), 104857600)
    calls = []
    monkeypatch.setattr("app.documents.parsing.ocr_image", lambda image, config: "Recognized text")
    assert (
        parse_file(path, kind, get_settings(), lambda: calls.append("OCR"))[0].text
        == "Recognized text"
    )
    assert calls


def test_chunk_offsets_hash_macro_archive_and_xml_safety(tmp_path):
    text_value = "学习资料\n" * 1000
    parts = chunks(text_value)
    assert parts[0][0] == 0 and parts[-1][1] == len(text_value)
    assert all(text_value[start:end] == content for start, end, content in parts)
    path = tmp_path / "unsafe.docx"
    data = io.BytesIO(office("docx"))
    with ZipFile(data, "a") as archive:
        archive.writestr("word/vbaProject.bin", b"macro")
    path.write_bytes(data.getvalue())
    with pytest.raises(ProcessingError, match="UNSAFE_ARCHIVE"):
        validate_file(path, "docx", hashlib.sha256(path.read_bytes()).hexdigest(), 104857600)
    with pytest.raises(ProcessingError, match="HASH_MISMATCH"):
        validate_file(path, "docx", "0" * 64, 104857600)


def test_real_ocr_when_available():
    if shutil.which("tesseract") is None:
        pytest.skip("Tesseract unavailable locally; real OCR runs in Linux CI")
    from PIL import ImageDraw

    image = Image.new("RGB", (1000, 220), "white")
    ImageDraw.Draw(image).text((40, 50), "CAMPUS LIBRARY 2026", fill="black", font_size=64)
    assert "CAMPUS" in ocr_image(image, get_settings()).upper()


def test_runtime_role_resource_grants_and_no_physical_delete(db, resource_fields, client, storage):
    doc_id = upload(client, resource_fields)
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE campus_app"))
        assert db.execute(text("SELECT count(*) FROM documents")).scalar() == 1
        db.execute(text("UPDATE documents SET description='allowed' WHERE id=:id"), {"id": doc_id})
        db.execute(text("RESET ROLE"))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("SET LOCAL ROLE campus_app"))
        db.execute(text("DELETE FROM documents"))


def test_review_audit_failure_rolls_back_and_retry_limit(
    client, db, resource_fields, storage, monkeypatch
):
    doc_id = upload(client, resource_fields)
    process(db, storage)
    original = __import__("app.documents.api", fromlist=["record_audit"]).record_audit

    def unavailable_audit(*args, **kwargs):
        raise SQLAlchemyError("synthetic failure")

    monkeypatch.setattr("app.documents.api.record_audit", unavailable_audit)
    result = client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "approve"})
    assert result.status_code == 503
    db.expire_all()
    doc = db.get(Document, uuid.UUID(doc_id))
    assert doc.status == "PENDING_REVIEW" and doc.reviewer_id is None
    assert client.get("/api/v1/documents").json()["total"] == 0
    monkeypatch.setattr("app.documents.api.record_audit", original)
    doc.status, doc.attempt = "FAILED", get_settings().processing_max_attempts
    db.commit()
    assert not client.get(f"/api/v1/documents/{doc_id}/manage").json()["retryable"]
    assert client.post(f"/api/v1/documents/{doc_id}/retry").status_code == 409


def test_worker_child_timeout_terminates_and_records_safe_failure(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    from app.documents.worker import run_child

    class TimedOut:
        pid = 1234
        waits = 0
        killed = False

        def wait(self, timeout=None):
            self.waits += 1
            if timeout is not None:
                raise subprocess.TimeoutExpired("private command", timeout)
            return -1

        def kill(self):
            self.killed = True

    process = TimedOut()
    failures = []
    monkeypatch.setattr("app.documents.worker.subprocess.Popen", lambda *args, **kw: process)
    # This assertion exercises the Windows termination branch on every platform.
    monkeypatch.setattr("app.documents.worker.os", SimpleNamespace(name="nt"))
    monkeypatch.setattr("app.documents.worker.fail", lambda *args: failures.append(args))
    run_child(uuid.uuid4(), uuid.uuid4(), get_settings())
    assert process.killed and process.waits == 2
    assert failures[0][-2:] == ("PROCESSING_TIMEOUT", "处理任务超过时间限制")


def test_storage_dependency_failure_is_safe_and_does_not_break_profile(
    client, db, resource_fields, storage
):
    doc_id = upload(client, resource_fields)
    process(db, storage)

    def unavailable_storage():
        raise StorageError("private-provider-secret")

    client.app.dependency_overrides[get_storage] = unavailable_storage
    response = client.get(f"/api/v1/documents/{doc_id}/file")
    assert response.status_code == 503
    assert "private-provider-secret" not in response.text
    assert client.get("/api/v1/auth/me").status_code == 200
