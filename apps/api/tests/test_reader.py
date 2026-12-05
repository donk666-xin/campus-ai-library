import io
import uuid

import boto3
import pytest
from botocore import UNSIGNED
from botocore.config import Config
from botocore.response import StreamingBody
from botocore.stub import Stubber
from fastapi import HTTPException
from sqlalchemy import select

from app.documents.models import DocumentSection
from app.documents.storage import S3Storage, get_storage
from app.models import AuditLog, UserPermission
from app.reader.ranges import byte_range
from tests.conftest import login
from tests.test_search_stars import catalog as search_catalog
from tests.test_search_stars import document

catalog = search_catalog


@pytest.fixture
def reading(client, db, catalog):
    doc, chunk = document(db, catalog, body="课程 😀 linear algebra 笔记", sha256="a" * 64)
    login(client, "student")
    base = f"/api/v1/documents/{doc.id}/reader"
    anchor = client.get(f"{base}/location/{chunk.id}").json()["anchor"]
    return doc, chunk, base, anchor


def add(client, base, anchor, kind="NOTE", **extra):
    return client.post(
        f"{base}/entries", json={"kind": kind, "anchor": anchor, "content": "私人内容", **extra}
    )


@pytest.mark.parametrize("kind", ["NOTE", "ANNOTATION", "HIGHLIGHT"])
def test_private_crud_and_conflict(client, db, reading, kind):
    doc, chunk, base, anchor = reading
    response = add(client, base, anchor, kind)
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["anchor"] == anchor
    route = f"/api/v1/reader/entries/{entry['id']}"
    assert client.get(f"{base}/entries?page=3").json()["items"][0]["id"] == entry["id"]
    assert not client.get(f"{base}/entries?page=2").json()["items"]
    updated = client.patch(route, json={"content": "更新后的笔记", "version": 1})
    assert updated.status_code == 200 and updated.json()["version"] == 2
    assert client.patch(route, json={"content": "旧标签页写入", "version": 1}).status_code == 409
    assert client.delete(route, params={"version": 1}).status_code == 409
    assert client.delete(route, params={"version": 2}).status_code == 204
    assert not client.get(f"{base}/entries").json()["items"]
    logs = db.scalars(select(AuditLog).where(AuditLog.action.like("reader.%"))).all()
    assert len(logs) == 3
    assert "私人内容" not in str([log.details for log in logs])
    assert "更新后的笔记" not in str([log.details for log in logs])


@pytest.mark.parametrize("other", ["other", "admin", "owner"])
def test_owner_and_admin_cannot_access_another_users_notes(client, reading, other):
    _, _, base, anchor = reading
    entry = add(client, base, anchor).json()
    client.post("/api/v1/auth/logout")
    login(client, other)
    assert client.get(f"{base}/entries").json()["items"] == []
    route = f"/api/v1/reader/entries/{entry['id']}"
    assert client.patch(route, json={"version": 1, "content": "篡改"}).status_code == 404
    assert client.delete(route, params={"version": 1}).status_code == 404
    assert (
        client.get(f"{base}/entries?user_id={entry.get('user_id', 'student')}").json()["items"]
        == []
    )


@pytest.mark.parametrize(
    "change,code",
    [
        ({"document_id": str(uuid.uuid4())}, 422),
        ({"page_number": 2}, 422),
        ({"page_number": 0}, 422),
        ({"chunk_id": str(uuid.uuid4())}, 422),
        ({"file_hash": "b" * 64}, 409),
        ({"quote": "伪造原文"}, 422),
        ({"location": {"section_id": str(uuid.uuid4())}}, 422),
        ({"location": {"rects": [{"x": 0.9, "y": 0, "width": 0.3, "height": 0.1}]}}, 422),
        ({"text_range": {"start": 4, "end": 4, "source": "pdf_text", "unit": "utf16"}}, 422),
        ({"text_range": {"start": 3, "end": 4, "source": "section_text", "unit": "utf16"}}, 422),
    ],
)
def test_invalid_locations_rejected(client, reading, change, code):
    _, _, base, anchor = reading
    assert add(client, base, {**anchor, **change}).status_code == code


def test_unicode_location_and_pdf_text_geometry(client, reading):
    _, _, base, anchor = reading
    anchor.update(
        quote="😀", text_range={"start": 3, "end": 5, "source": "section_text", "unit": "utf16"}
    )
    assert add(client, base, anchor, "HIGHLIGHT").status_code == 201
    anchor.update(text_range={"start": 3, "end": 5, "source": "pdf_text", "unit": "utf16"})
    anchor["location"]["rects"] = [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.02}]
    assert add(client, base, anchor, "HIGHLIGHT").status_code == 201


def test_location_must_belong_to_document(client, db, catalog, reading):
    _, _, base, anchor = reading
    other, other_chunk = document(db, catalog)
    assert add(client, base, {**anchor, "chunk_id": str(other_chunk.id)}).status_code == 422
    assert client.get(f"{base}/location/{other_chunk.id}").status_code == 404


def test_permissions_csrf_and_user_id_spoofing(client, db, accounts, reading):
    doc, _, base, anchor = reading
    assert add(client, base, anchor, user_id=str(accounts["owner"].id)).status_code == 422
    saved = client.headers.pop("X-CSRF-Token")
    assert add(client, base, anchor).status_code == 403
    client.headers["X-CSRF-Token"] = saved
    db.add(
        UserPermission(
            user_id=accounts["student"].id, permission_code="document.view", allowed=False
        )
    )
    db.commit()
    assert client.get(base).status_code == 403
    assert add(client, base, anchor).status_code == 403
    client.post("/api/v1/auth/logout")
    assert client.get(base).status_code == 401
    assert add(client, base, anchor).status_code == 401


def test_unpublished_and_deleted_docs_are_private(client, db, reading):
    doc, _, base, anchor = reading
    doc.status = "PENDING_REVIEW"
    db.commit()
    assert client.get(base).status_code in (403, 404)
    assert add(client, base, anchor).status_code in (403, 404)
    client.post("/api/v1/auth/logout")
    login(client, "owner")
    assert client.get(base).status_code == 200


def test_search_page_chunk_deeplink_and_large_document_pagination(client, db, reading):
    doc, chunk, base, anchor = reading
    for page in range(4, 504):
        db.add(
            DocumentSection(
                document_id=doc.id,
                ordinal=page,
                page_number=page,
                title=f"Page {page}",
                kind="PAGE",
                text_content=f"😀 linear algebra lesson {page}",
            )
        )
    db.commit()
    assert client.get(base).json()["page_count"] == 503
    first = client.get(f"{base}/search?q=algebra").json()
    assert len(first["items"]) == 30 and first["has_more"]
    assert first["items"][0]["page_number"] == 3
    assert first["items"][0]["anchor"]["quote"] == "algebra"
    assert add(client, base, first["items"][0]["anchor"], "HIGHLIGHT").status_code == 201
    tail = client.get(f"{base}/search?q=algebra&offset=500").json()
    assert len(tail["items"]) == 1 and not tail["has_more"]
    assert client.get(f"{base}/search?q=%25").json()["items"] == []
    assert client.get(f"/api/v1/documents/{doc.id}/location/{chunk.id}").json()["anchor"] == anchor
    assert client.get(f"{base}/pages/503").json()["text"].endswith("503")
    assert client.get(f"{base}/pages/504").status_code == 404


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ("bytes=0-3", (0, 3)),
        ("bytes=4-", (4, 9)),
        ("bytes=-3", (7, 9)),
        ("bytes=0-999", (0, 9)),
        ("bytes=-999", (0, 9)),
    ],
)
def test_byte_ranges(value, expected):
    assert byte_range(value, 10) == expected


@pytest.mark.parametrize(
    "value",
    [
        "bytes=10-",
        "bytes=5-2",
        "bytes=-0",
        "bytes=",
        "items=0-1",
        "bytes=0-1,3-4",
        "bytes=" + "9" * 100 + "-",
    ],
)
def test_invalid_byte_ranges(value):
    with pytest.raises(HTTPException) as error:
        byte_range(value, 10)
    assert error.value.status_code == 416
    assert error.value.headers["Content-Range"] == "bytes */10"


def test_s3_range_is_forwarded_and_closed():
    store = S3Storage.__new__(S3Storage)
    store.bucket = "test"
    store.client = boto3.client(
        "s3", region_name="us-east-1", config=Config(signature_version=UNSIGNED)
    )
    body = StreamingBody(io.BytesIO(b"345"), 3)
    with Stubber(store.client) as stub:
        stub.add_response(
            "get_object", {"Body": body}, {"Bucket": "test", "Key": "file", "Range": "bytes=3-5"}
        )
        assert b"".join(store.stream_range("file", 3, 5)) == b"345"
        assert body._raw_stream.closed
        stub.assert_no_pending_responses()


def test_range_http_auth_and_visibility(client, db, accounts, reading):
    doc, _, _, _ = reading
    doc.object_key, doc.size_bytes, doc.detected_mime = "test", 10, "application/pdf"
    db.commit()
    calls = []

    class Store:
        def stream(self, key):
            return iter([b"0123456789"])

        def stream_range(self, key, start, end):
            calls.append((start, end))
            return iter([b"0123456789"[start : end + 1]])

    client.app.dependency_overrides[get_storage] = Store
    route = f"/api/v1/documents/{doc.id}/file?download=false"
    response = client.get(route, headers={"Range": "bytes=3-5"})
    assert response.status_code == 206 and response.content == b"345"
    assert response.headers["content-range"] == "bytes 3-5/10"
    assert response.headers["content-length"] == "3"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["cache-control"] == "no-store"
    assert client.get(route).content == b"0123456789"
    assert client.get(route, headers={"Range": "bytes=99-"}).status_code == 416
    doc.status = "PENDING_REVIEW"
    db.commit()
    assert client.get(route, headers={"Range": "bytes=0-2"}).status_code in (403, 404)
    client.post("/api/v1/auth/logout")
    assert client.get(route, headers={"Range": "bytes=0-2"}).status_code == 401
    assert calls == [(3, 5)]
