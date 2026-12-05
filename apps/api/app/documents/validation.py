import hashlib
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring
from PIL import Image

MIMES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain",
    "md": "text/markdown",
    "markdown": "text/markdown",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}
IMAGE_FORMATS = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
    "BMP": "image/bmp",
    "TIFF": "image/tiff",
}
OFFICE_PARTS = {
    "docx": "word/document.xml",
    "pptx": "ppt/presentation.xml",
    "xlsx": "xl/workbook.xml",
}
Image.MAX_IMAGE_PIXELS = 20_000_000


class ProcessingError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(code)


def extension(filename: str) -> str:
    kind = Path(filename).suffix.lower().lstrip(".")
    if kind not in MIMES:
        raise ProcessingError("UNSUPPORTED_FILE", "文件格式不受支持")
    return kind


def validate_declared(kind: str, mime: str) -> None:
    allowed = {MIMES[kind], "application/octet-stream"}
    if kind in {"md", "markdown"}:
        allowed.add("text/plain")
    if mime.lower().split(";", 1)[0].strip() not in allowed:
        raise ProcessingError("MIME_MISMATCH", "声明 MIME 与文件格式不一致")


def text_decode(data: bytes) -> str:
    try:
        value = data.decode(
            "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        )
    except UnicodeError:
        raise ProcessingError(
            "INVALID_ENCODING", "文本文件需使用 UTF-8 或带 BOM 的 UTF-16 编码"
        ) from None
    if "\x00" in value or any(ord(c) < 32 and c not in "\n\r\t\f" for c in value):
        raise ProcessingError("INVALID_TEXT", "文件含有二进制控制字符")
    return value


def validate_zip(path: Path, kind: str) -> None:
    try:
        with ZipFile(path) as archive:
            items = archive.infolist()
            if len(items) > 5000 or sum(i.file_size for i in items) > 200 * 1024 * 1024:
                raise ProcessingError("ARCHIVE_LIMIT", "Office 文件解压规模超过限制")
            for item in items:
                if (
                    item.flag_bits & 1
                    or item.file_size > 50 * 1024 * 1024
                    or item.file_size / max(1, item.compress_size) > 200
                ):
                    raise ProcessingError("ARCHIVE_LIMIT", "Office 文件含加密项或过高压缩比")
                if (
                    "vbaproject" in item.filename.lower()
                    or item.filename.startswith("/")
                    or ".." in Path(item.filename.replace("\\", "/")).parts
                ):
                    raise ProcessingError("UNSAFE_ARCHIVE", "不支持含宏或不安全路径的 Office 文件")
            if (
                OFFICE_PARTS[kind] not in archive.namelist()
                or "[Content_Types].xml" not in archive.namelist()
            ):
                raise ProcessingError("MIME_MISMATCH", "Office 内容与文件扩展名不一致")
            types = archive.read("[Content_Types].xml")
            fromstring(types)
            if b"macroenabled" in types.lower():
                raise ProcessingError("UNSAFE_ARCHIVE", "不支持含宏的 Office 文件")
            expected = {
                "docx": b"wordprocessingml.document.main+xml",
                "pptx": b"presentationml.presentation.main+xml",
                "xlsx": b"spreadsheetml.sheet.main+xml",
            }[kind]
            if expected not in types:
                raise ProcessingError("MIME_MISMATCH", "Office MIME 内容类型不正确")
            if archive.testzip() is not None:
                raise ProcessingError("INVALID_ARCHIVE", "Office 文件校验失败")
    except ProcessingError:
        raise
    except (BadZipFile, KeyError, ValueError):
        raise ProcessingError("INVALID_ARCHIVE", "Office 文件损坏") from None


def validate_file(path: Path, kind: str, sha256: str, max_bytes: int) -> str:
    if not 0 < path.stat().st_size <= max_bytes:
        raise ProcessingError("FILE_SIZE_LIMIT", "文件为空或超过大小限制")
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != sha256:
            raise ProcessingError("HASH_MISMATCH", "对象存储文件校验失败")
    with path.open("rb") as source:
        header = source.read(16)
    if kind == "pdf":
        if not header.startswith(b"%PDF-"):
            raise ProcessingError("MIME_MISMATCH", "文件内容不是 PDF")
    elif kind in OFFICE_PARTS:
        validate_zip(path, kind)
    elif kind in {"txt", "md", "markdown"}:
        if header.startswith(
            (b"%PDF-", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"RIFF", b"BM")
        ):
            raise ProcessingError("MIME_MISMATCH", "二进制文件不能作为文本上传")
        text_decode(path.read_bytes())
    else:
        try:
            with Image.open(path) as image:
                if IMAGE_FORMATS.get(image.format or "") != MIMES[kind]:
                    raise ProcessingError("MIME_MISMATCH", "图片内容与扩展名不一致")
                if image.width * image.height > 20_000_000:
                    raise ProcessingError("IMAGE_LIMIT", "图片像素超过限制")
                image.verify()
        except ProcessingError:
            raise
        except Exception:
            raise ProcessingError("INVALID_IMAGE", "图片格式损坏或像素超过限制") from None
    return MIMES[kind]
