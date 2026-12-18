"""Where generated files are kept (Phase 7): the PDF reports.

Files are addressed by a key such as ``reports/<organisation id>/<report id>.pdf``. Nothing
outside the app ever reads a key: downloads go through the API, which checks who is asking
first, so no file has a public address.

Development and tests keep files on this machine, under ``FILE_STORAGE_DIR``. A deployed
site keeps them in an S3 bucket, named by ``FILE_STORAGE_BUCKET``: the API and the worker
run in separate containers, and a container's own folder is lost at the next release.
``FileStorage`` is what both sit behind.
"""

import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.settings import get_settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

# Lower-case segments of letters, digits, dashes and underscores, the last one with an
# extension: no "..", no leading slash, nothing a path could escape the root with.
KEY_PATTERN: Final = re.compile(r"[a-z0-9_-]+(/[a-z0-9_-]+)*\.[a-z0-9]+")


# What S3 answers when the bucket holds no such file.
S3_MISSING: Final = frozenset({"NoSuchKey", "404"})
# A PDF is small; a bucket that does not answer within these is treated as failed.
S3_CONNECT_TIMEOUT_SECONDS: Final = 5
S3_READ_TIMEOUT_SECONDS: Final = 30
S3_ATTEMPTS: Final = 3


class StorageError(OSError):
    """The store could not be reached or refused the request. An ``OSError``, as a full
    disk is for files on this machine, so callers handle both stores the same way."""


class FileStorage(Protocol):
    """Every failure is an ``OSError``; a missing file is its ``FileNotFoundError``."""

    def put(self, key: str, data: bytes) -> None: ...

    def get(self, key: str) -> bytes:
        """The file's bytes. Raises ``FileNotFoundError`` when there is none."""
        ...

    def delete(self, key: str) -> None:
        """Removes the file. Deleting a file that is not there is not an error."""
        ...


def check_key(key: str) -> str:
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError(f"Not a storage key: {key!r}")
    return key


class LocalFileStorage:
    """Files on this machine, under ``root``. Writes are atomic: a reader sees the whole
    file or none of it."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"Not a storage key: {key!r}")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3FileStorage:
    """Files in one S3 bucket, the key as the object's name. The bucket is private and
    encrypts what it holds (set where the bucket is made); the app never hands out an S3
    address, so a file is still only reached through the API."""

    def __init__(self, bucket: str, client: "S3Client") -> None:
        self.bucket = bucket
        self.client = client

    def put(self, key: str, data: bytes) -> None:
        check_key(key)
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        except (ClientError, BotoCoreError) as error:
            raise StorageError(_describe("stored", error)) from None

    def get(self, key: str) -> bytes:
        check_key(key)
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as error:
            if _code(error) in S3_MISSING:
                raise FileNotFoundError(key) from None
            raise StorageError(_describe("read", error)) from None
        except BotoCoreError as error:
            raise StorageError(_describe("read", error)) from None

    def delete(self, key: str) -> None:
        check_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (ClientError, BotoCoreError) as error:
            raise StorageError(_describe("deleted", error)) from None


def _code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


def _describe(what: str, error: ClientError | BotoCoreError) -> str:
    """The kind of failure only. The SDK's own message can quote the request, and the
    key in it names an organisation."""
    kind = _code(error) if isinstance(error, ClientError) else type(error).__name__
    return f"The file could not be {what} in S3 ({kind or type(error).__name__})."


@lru_cache
def _s3_storage(bucket: str) -> S3FileStorage:
    """One client per process: it is safe to share between threads and keeps its
    connections. Credentials and the region come from where the container runs (its role),
    never from a setting of ours."""
    client = boto3.client(
        "s3",
        config=Config(
            connect_timeout=S3_CONNECT_TIMEOUT_SECONDS,
            read_timeout=S3_READ_TIMEOUT_SECONDS,
            retries={"max_attempts": S3_ATTEMPTS, "mode": "standard"},
        ),
    )
    return S3FileStorage(bucket, client)


_override: FileStorage | None = None


def get_storage() -> FileStorage:
    if _override is not None:
        return _override
    settings = get_settings()
    if settings.file_storage_bucket:
        return _s3_storage(settings.file_storage_bucket)
    return LocalFileStorage(settings.file_storage_dir)


def override_storage(storage: FileStorage | None) -> None:
    """Tests keep their files in a temporary folder."""
    global _override  # noqa: PLW0603
    _override = storage
