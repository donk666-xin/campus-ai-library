import hashlib
import io
import os
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

import boto3
import pytest
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from defusedxml.common import DefusedXmlException

from app.config import get_settings
from app.documents.parsing import ordered_parts, parse_file, xml_text
from app.documents.storage import S3Storage, StorageError
from app.documents.validation import ProcessingError, validate_file


def simple_pdf(with_text=True):
    stream = b"BT /F1 24 Tf 50 700 Td (Campus Library) Tj ET" if with_text else b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(data)


@pytest.mark.parametrize("with_text", [True, False])
def test_pdf_native_text_and_ocr_fallback(tmp_path, monkeypatch, with_text):
    path = tmp_path / "test.pdf"
    path.write_bytes(simple_pdf(with_text))
    validate_file(path, "pdf", hashlib.sha256(path.read_bytes()).hexdigest(), 104857600)
    monkeypatch.setattr("app.documents.parsing.ocr_image", lambda image, settings: "OCR text")
    calls = []
    sections = parse_file(path, "pdf", get_settings(), lambda: calls.append(True))
    assert sections[0].page == 1
    assert ("Campus Library" if with_text else "OCR text") in sections[0].text
    assert bool(calls) == (not with_text)


def test_xml_entities_archive_bomb_and_reordered_parts(tmp_path):
    with pytest.raises(DefusedXmlException):
        xml_text(b'<!DOCTYPE r [<!ENTITY e "secret">]><r>&e;</r>', "t")
    path = tmp_path / "bomb.docx"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("large.xml", b"x" * 1_000_000)
    with pytest.raises(ProcessingError, match="ARCHIVE_LIMIT"):
        validate_file(path, "docx", hashlib.sha256(path.read_bytes()).hexdigest(), 104857600)
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<r xmlns:s="urn:s" xmlns:r="urn:r">'
            '<s:sheet name="Second first" r:id="two"/>'
            '<s:sheet name="First second" r:id="one"/></r>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            "<Relationships>"
            '<Relationship Id="one" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="two" Target="/xl/worksheets/sheet2.xml"/>'
            "</Relationships>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", "<r/>")
        archive.writestr("xl/worksheets/sheet2.xml", "<r/>")
    with ZipFile(data) as archive:
        assert ordered_parts(archive, "xl/workbook.xml", "sheet", "xl/worksheets/") == [
            ("xl/worksheets/sheet2.xml", "Second first"),
            ("xl/worksheets/sheet1.xml", "First second"),
        ]


def storage_client(endpoint="http://localhost:9000"):
    storage = S3Storage.__new__(S3Storage)
    storage.bucket = "campus-test"
    storage.client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id="test-access",
        aws_secret_access_key="test-secret",
    )
    return storage


def test_s3_requests_private_stream_and_safe_errors(tmp_path):
    storage = storage_client()
    path = tmp_path / "content.txt"
    path.write_bytes(b"content")
    body = StreamingBody(io.BytesIO(b"content"), 7)
    with Stubber(storage.client) as stub:
        stub.add_response(
            "put_object",
            {},
            {
                "Bucket": storage.bucket,
                "Key": "uploads/test",
                "Body": ANY,
                "ContentLength": 7,
                "ContentType": "text/plain",
            },
        )
        stub.add_response(
            "copy_object",
            {},
            {
                "Bucket": storage.bucket,
                "Key": "library/test",
                "CopySource": {"Bucket": storage.bucket, "Key": "uploads/test"},
                "ContentType": "text/plain",
                "MetadataDirective": "REPLACE",
            },
        )
        stub.add_response(
            "get_object",
            {"Body": body},
            {
                "Bucket": storage.bucket,
                "Key": "library/test",
            },
        )
        stub.add_response("delete_object", {}, {"Bucket": storage.bucket, "Key": "uploads/test"})
        stub.add_client_error("get_object", service_message="secret-provider-details")
        storage.put_file("uploads/test", path, "text/plain")
        storage.copy("uploads/test", "library/test", "text/plain")
        storage.get_file("library/test", tmp_path / "download.txt")
        assert (tmp_path / "download.txt").read_bytes() == b"content"
        assert body._raw_stream.closed
        storage.delete("uploads/test")
        with pytest.raises(StorageError, match="^STORAGE_READ_FAILED$"):
            storage.stream("missing")
        stub.assert_no_pending_responses()


def test_real_s3_when_configured(tmp_path):
    endpoint = os.getenv("TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("TEST_S3_ENDPOINT not set; real S3 integration runs in CI")
    storage = storage_client(endpoint)
    storage.client.create_bucket(Bucket=storage.bucket)
    key = "test/" + uuid.uuid4().hex
    path = tmp_path / "object.txt"
    path.write_bytes(b"campus integration")
    try:
        storage.put_file(key, path, "text/plain")
        storage.copy(key, key + "-copy", "text/plain")
        storage.get_file(key + "-copy", tmp_path / "download.txt")
        assert (tmp_path / "download.txt").read_bytes() == path.read_bytes()
        anonymous = boto3.client(
            "s3", endpoint_url=endpoint, config=Config(signature_version=UNSIGNED)
        )
        with pytest.raises(ClientError) as rejected:
            anonymous.get_object(Bucket=storage.bucket, Key=key)
        assert rejected.value.response["Error"]["Code"] == "AccessDenied"
    finally:
        storage.delete(key)
        storage.delete(key + "-copy")
