"""File storage: what a key may be, that local files stay under the root, and that the
S3 store asks the bucket for exactly the key and reports failures as the local one does."""

import io
from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ConnectTimeoutError
from botocore.response import StreamingBody
from botocore.stub import Stubber

from app.core import storage as storage_module
from app.core.settings import get_settings
from app.core.storage import (
    LocalFileStorage,
    S3FileStorage,
    StorageError,
    check_key,
    get_storage,
    override_storage,
)

BUCKET = "example-report-files"
KEY = "reports/org/report.pdf"
PDF = b"%PDF-1.7"


def test_put_get_delete(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    storage.put("reports/org/report.pdf", b"%PDF-1.7")
    assert storage.get("reports/org/report.pdf") == b"%PDF-1.7"
    storage.put("reports/org/report.pdf", b"%PDF-2.0")  # replaced whole
    assert storage.get("reports/org/report.pdf") == b"%PDF-2.0"
    assert [p.name for p in (tmp_path / "reports" / "org").iterdir()] == ["report.pdf"]
    storage.delete("reports/org/report.pdf")
    storage.delete("reports/org/report.pdf")  # deleting twice is fine
    with pytest.raises(FileNotFoundError):
        storage.get("reports/org/report.pdf")


@pytest.mark.parametrize(
    "key",
    [
        "../outside.pdf",
        "/etc/passwd",
        "reports/../../outside.pdf",
        "reports/a b.pdf",
        "reports/UPPER.pdf",
        "reports/no-extension",
        "",
        "reports//double.pdf",
    ],
)
def test_keys_that_could_leave_the_root_are_refused(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="Not a storage key"):
        check_key(key)
    with pytest.raises(ValueError, match="Not a storage key"):
        LocalFileStorage(tmp_path).put(key, b"x")


@pytest.fixture
def s3() -> Iterator[tuple[S3FileStorage, Stubber]]:
    """An S3 store whose client answers from a script: a request that differs from the
    expected one, or one more than expected, fails the test. Nothing reaches the network."""
    client = boto3.client(
        "s3",
        region_name="eu-west-2",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stubber:
        yield S3FileStorage(BUCKET, client), stubber
        stubber.assert_no_pending_responses()


def test_s3_put_get_delete(s3: tuple[S3FileStorage, Stubber]) -> None:
    storage, stubber = s3
    stubber.add_response("put_object", {}, {"Bucket": BUCKET, "Key": KEY, "Body": PDF})
    stubber.add_response(
        "get_object",
        {"Body": StreamingBody(io.BytesIO(PDF), len(PDF))},
        {"Bucket": BUCKET, "Key": KEY},
    )
    stubber.add_response("delete_object", {}, {"Bucket": BUCKET, "Key": KEY})
    storage.put(KEY, PDF)
    assert storage.get(KEY) == PDF
    storage.delete(KEY)


@pytest.mark.parametrize("code", ["NoSuchKey", "404"])
def test_s3_a_missing_file_is_file_not_found(s3: tuple[S3FileStorage, Stubber], code: str) -> None:
    storage, stubber = s3
    stubber.add_client_error("get_object", service_error_code=code, http_status_code=404)
    with pytest.raises(FileNotFoundError):
        storage.get(KEY)


@pytest.mark.parametrize("method", ["put_object", "get_object", "delete_object"])
def test_s3_a_refusal_is_an_os_error_that_names_no_key(
    s3: tuple[S3FileStorage, Stubber], method: str
) -> None:
    """The report task fails a report on ``OSError``; the message is logged, and the key
    in the SDK's own message names an organisation."""
    storage, stubber = s3
    stubber.add_client_error(
        method,
        service_error_code="AccessDenied",
        service_message=f"not allowed on arn:aws:s3:::{BUCKET}/{KEY}",
        http_status_code=403,
    )
    calls = {
        "put_object": lambda: storage.put(KEY, PDF),
        "get_object": lambda: storage.get(KEY),
        "delete_object": lambda: storage.delete(KEY),
    }
    with pytest.raises(StorageError) as raised:
        calls[method]()
    assert isinstance(raised.value, OSError)
    assert not isinstance(raised.value, FileNotFoundError)
    assert "AccessDenied" in str(raised.value)
    assert KEY not in str(raised.value)
    assert raised.value.__cause__ is None  # the SDK's error is not carried into the log


def test_s3_an_unreachable_bucket_is_an_os_error(
    s3: tuple[S3FileStorage, Stubber], monkeypatch: pytest.MonkeyPatch
) -> None:
    storage, _ = s3

    def unreachable(**kwargs: object) -> None:
        raise ConnectTimeoutError(endpoint_url="https://s3.example")

    monkeypatch.setattr(storage.client, "put_object", unreachable)
    monkeypatch.setattr(storage.client, "get_object", unreachable)
    with pytest.raises(StorageError, match="ConnectTimeoutError"):
        storage.put(KEY, PDF)
    with pytest.raises(StorageError, match="ConnectTimeoutError"):
        storage.get(KEY)


@pytest.mark.parametrize("key", ["../outside.pdf", "/etc/passwd", "reports/UPPER.pdf", ""])
def test_s3_refuses_a_bad_key_before_asking_the_bucket(
    s3: tuple[S3FileStorage, Stubber], key: str
) -> None:
    storage, _ = s3  # no response is scripted: a request would fail the test
    with pytest.raises(ValueError, match="Not a storage key"):
        storage.put(key, PDF)
    with pytest.raises(ValueError, match="Not a storage key"):
        storage.get(key)
    with pytest.raises(ValueError, match="Not a storage key"):
        storage.delete(key)


def test_the_bucket_setting_chooses_the_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    override_storage(None)  # the suite's temporary folder; put back by its own fixture
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-2")
    monkeypatch.setattr(get_settings(), "file_storage_dir", tmp_path)
    storage_module._s3_storage.cache_clear()
    try:
        local = get_storage()
        assert isinstance(local, LocalFileStorage)
        assert local.root == tmp_path

        monkeypatch.setattr(get_settings(), "file_storage_bucket", BUCKET)
        remote = get_storage()
        assert isinstance(remote, S3FileStorage)
        assert remote.bucket == BUCKET
        assert get_storage() is remote  # one client per process
        config = remote.client.meta.config
        # A bucket that does not answer fails the report; it never hangs the worker.
        assert getattr(config, "connect_timeout", None) == storage_module.S3_CONNECT_TIMEOUT_SECONDS
        assert getattr(config, "read_timeout", None) == storage_module.S3_READ_TIMEOUT_SECONDS
    finally:
        storage_module._s3_storage.cache_clear()
