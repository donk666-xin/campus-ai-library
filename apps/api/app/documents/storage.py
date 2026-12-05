from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import boto3
from botocore.config import Config as S3Config

from app.config import get_settings


class StorageError(Exception):
    pass


class ObjectStorage(Protocol):
    def put_file(self, key: str, path: Path, mime: str) -> None: ...
    def get_file(self, key: str, path: Path) -> None: ...
    def copy(self, source: str, target: str, mime: str) -> None: ...
    def delete(self, key: str) -> None: ...
    def stream(self, key: str) -> Iterator[bytes]: ...
    def stream_range(self, key: str, start: int, end: int) -> Iterator[bytes]: ...


class S3Storage:
    def __init__(self) -> None:
        settings = get_settings()
        if (
            not settings.s3_access_key.get_secret_value()
            or not settings.s3_secret_key.get_secret_value()
        ):
            raise StorageError("STORAGE_NOT_CONFIGURED")
        self.bucket = settings.s3_bucket
        self.client: Any = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            config=S3Config(
                connect_timeout=3,
                read_timeout=30,
                retries={"max_attempts": 2},
                s3={"addressing_style": "path"},
            ),
        )

    def put_file(self, key: str, path: Path, mime: str) -> None:
        try:
            with path.open("rb") as data:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=data,
                    ContentLength=path.stat().st_size,
                    ContentType=mime,
                )
        except Exception:
            raise StorageError("STORAGE_WRITE_FAILED") from None

    def get_file(self, key: str, path: Path) -> None:
        try:
            size = 0
            with path.open("wb") as target:
                for data in self.stream(key):
                    size += len(data)
                    if size > get_settings().upload_max_bytes:
                        raise StorageError("STORAGE_SIZE_LIMIT")
                    target.write(data)
        except Exception:
            raise StorageError("STORAGE_READ_FAILED") from None

    def copy(self, source: str, target: str, mime: str) -> None:
        if source == target:
            return
        try:
            self.client.copy_object(
                Bucket=self.bucket,
                Key=target,
                CopySource={"Bucket": self.bucket, "Key": source},
                ContentType=mime,
                MetadataDirective="REPLACE",
            )
        except Exception:
            raise StorageError("STORAGE_WRITE_FAILED") from None

    def delete(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception:
            raise StorageError("STORAGE_DELETE_FAILED") from None

    def stream(self, key: str) -> Iterator[bytes]:
        return self._stream(key)

    def stream_range(self, key: str, start: int, end: int) -> Iterator[bytes]:
        return self._stream(key, f"bytes={start}-{end}")

    def _stream(self, key: str, byte_range: str | None = None) -> Iterator[bytes]:
        try:
            arguments: dict[str, Any] = {"Bucket": self.bucket, "Key": key}
            if byte_range:
                arguments["Range"] = byte_range
            body = self.client.get_object(**arguments)["Body"]
        except Exception:
            raise StorageError("STORAGE_READ_FAILED") from None

        def chunks() -> Iterator[bytes]:
            try:
                while data := body.read(256 * 1024):
                    yield data
            except Exception:
                raise StorageError("STORAGE_READ_FAILED") from None
            finally:
                body.close()

        return chunks()


@lru_cache
def get_storage() -> ObjectStorage:
    return S3Storage()
