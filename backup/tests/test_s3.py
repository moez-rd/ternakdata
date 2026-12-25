"""Backups in S3 storage. Its key has only the least rights that the docs give, but where a test
says otherwise."""

import json
import os
import signal
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from backup.s3 import S3
from backup.settings import RUSTFS, BackupError, S3Settings
from tests.conftest import RECOVERY_PASSWORD, Platform, wait_until, write
from tests.s3 import ENDPOINT, FOLDER, ROOT, Bucket, Line, buckets, policy

LARGE = 40_000_000


@pytest.fixture
def bucket(platform: Platform) -> Bucket:
    """A new bucket, which is the platform's backup destination."""
    bucket = Bucket()
    bucket.use(platform)
    return bucket


@pytest.fixture
def line(platform: Platform, bucket: Bucket) -> Iterator[Line]:
    """The platform's connection to the bucket."""
    line = Line()
    bucket.use(platform, line.endpoint)
    platform.patience = 2
    yield line
    line.close()


def test_backups_go_to_a_folder_of_a_bucket_and_come_back(
    platform: Platform, bucket: Bucket
) -> None:
    write(RUSTFS / "bucket" / "large.parquet", os.urandom(LARGE))
    # Someone else's file, and the folder as a storage console makes it.
    others = {"photos/cow.jpg": 5, f"{FOLDER}/": 0}
    bucket.put("photos/cow.jpg", b"a cow")
    bucket.put(f"{FOLDER}/", b"")
    # What restic was started with.
    platform.shim("restic", before=f"cat /proc/*/cmdline >> {platform.shims}/arguments")
    assert platform.listed() == []
    assert bucket.contents() == others

    output = platform.back_up("2026-03-02")
    first = sum(bucket.contents().values())
    write(RUSTFS / "bucket" / "orders.parquet", "more orders")
    platform.back_up("2026-03-03")

    assert len(platform.listed()) == 2
    assert first > LARGE
    assert sum(bucket.contents().values()) - first < LARGE / 4
    files = platform.restore() / "rustfs" / "bucket"
    assert (files / "orders.parquet").read_text() == "more orders"
    assert (files / "large.parquet").stat().st_size == LARGE

    stored = bucket.contents()
    assert others.items() <= stored.items()
    assert all(key.startswith(f"{FOLDER}/") for key in stored.keys() - others.keys())
    # restic removed its locks: the key has the right to.
    assert not any("/locks/" in key for key in stored)

    arguments = (platform.shims / "arguments").read_text().replace("\0", " ")
    assert "part:files-1" in arguments
    for secret in (*bucket.key, RECOVERY_PASSWORD):
        assert secret not in output
        assert secret not in arguments


def test_the_history_says_where_backups_go_without_a_secret(
    platform: Platform, bucket: Bucket
) -> None:
    platform.back_up()
    with platform.service():
        wait_until(lambda: platform.state() != {})
    # The key's secret is wrong, which S3 storage answers with the key.
    platform.env["AWS_SECRET_ACCESS_KEY"] = "wrong"
    assert platform.run("now")[0] == 1

    state = platform.state()
    assert state["destination"] == {
        "kind": "s3",
        "endpoint": ENDPOINT,
        "bucket": bucket.name,
        "folder": FOLDER,
    }
    assert platform.history()[0]["status"] == "failed"
    told = json.dumps([state, platform.history()])
    for secret in (*bucket.key, RECOVERY_PASSWORD, os.environ["PGPASSWORD"]):
        assert secret not in told


def test_a_whole_bucket_can_be_the_destination(platform: Platform) -> None:
    Bucket(folder="").use(platform)

    platform.back_up()

    assert len(platform.listed()) == 1


@contextmanager
def server(
    handler: type[BaseHTTPRequestHandler], certificate: Path | None = None
) -> Generator[str]:
    """A web server of a test. Gives its address."""
    http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    if certificate:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        http.socket = context.wrap_socket(http.socket, server_side=True)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        yield f"{'https' if certificate else 'http'}://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        http.server_close()


class Website(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"<html>No such page</html>")


def refused(platform: Platform, command: str) -> str:
    """What a command says that stops before it makes a backup, and soon."""
    started = time.monotonic()
    code, output = platform.run(command)
    assert code == 1, output
    assert time.monotonic() - started < 15
    assert "Copying" not in output
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        assert platform.env[key] not in output
    return output.splitlines()[-1]


@pytest.mark.parametrize("command", ["now", "list"])
def test_a_missing_bucket_is_named_and_not_made(
    platform: Platform, bucket: Bucket, command: str
) -> None:
    missing = f"{bucket.name}-typo"
    platform.env["BACKUP_S3_BUCKET"] = missing
    # The storage does not tell this key more.
    assert f"may not use the bucket {missing} at {ENDPOINT}, or there is none" in refused(
        platform, command
    )

    # One that could make it.
    platform.env |= {"AWS_ACCESS_KEY_ID": ROOT[0], "AWS_SECRET_ACCESS_KEY": ROOT[1]}
    assert f"{ENDPOINT} has no bucket {missing}. Make it there" in refused(platform, command)
    assert missing not in buckets()


@pytest.mark.parametrize(
    ("setting", "value", "said"),
    [
        ("BACKUP_S3_ENDPOINT", "http://nohost.invalid", "http://nohost.invalid cannot be reached"),
        ("BACKUP_S3_ENDPOINT", "http://s3:1", "cannot be reached: Connection refused"),
        ("BACKUP_S3_ENDPOINT", "https://s3:9000", "no secure connection that can be trusted"),
        ("AWS_ACCESS_KEY_ID", "another-key", "does not know the key. Check BACKUP_S3_ACCESS_KEY"),
        ("AWS_SECRET_ACCESS_KEY", "another-secret", "secret is wrong. Check BACKUP_S3_SECRET_KEY"),
    ],
)
def test_a_wrong_address_or_key_is_named(
    platform: Platform, bucket: Bucket, setting: str, value: str, said: str
) -> None:
    platform.env[setting] = value

    assert said in refused(platform, "now")
    assert bucket.contents() == {}


def test_an_address_of_something_else_is_named(
    platform: Platform, bucket: Bucket, tmp_path: Path
) -> None:
    with server(Website) as address:
        platform.env["BACKUP_S3_ENDPOINT"] = address
        assert f"{address} does not answer as S3 storage does: HTTP 404" in refused(
            platform, "list"
        )

    certificate = tmp_path / "certificate.pem"
    subprocess.run(
        "openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=127.0.0.1 "
        "-addext subjectAltName=IP:127.0.0.1".split()
        + ["-keyout", str(certificate), "-out", f"{certificate}.crt"],
        check=True,
        capture_output=True,
    )
    with certificate.open("a") as both:
        both.write(Path(f"{certificate}.crt").read_text())
    with server(Website, certificate) as address:
        platform.env["BACKUP_S3_ENDPOINT"] = address
        output = refused(platform, "list")
        assert f"{address} has no secure connection that can be trusted" in output
        assert "self-signed certificate" in output


def test_a_key_without_the_rights_is_named(platform: Platform, bucket: Bucket) -> None:
    other = Bucket()
    platform.env["BACKUP_S3_BUCKET"] = other.name
    assert f"The key may not use the bucket {other.name}" in refused(platform, "now")
    assert other.contents() == {}

    # One that may only read.
    bucket.use(platform)
    rights = policy(bucket.name, FOLDER)
    for statement in rights["Statement"]:
        statement["Action"] = [
            action
            for action in statement["Action"]
            if action not in ("s3:PutObject", "s3:DeleteObject")
        ]
    bucket.allow(rights)
    assert "The key may not read or store files there" in refused(platform, "now")
    assert bucket.contents() == {}


def test_old_backups_go_only_with_the_right_to_delete_and_the_new_one_counts_without_it(
    platform: Platform, bucket: Bucket
) -> None:
    platform.env |= {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}
    rights = policy(bucket.name, FOLDER)
    for statement in rights["Statement"]:
        if "s3:DeleteObject" in statement["Action"]:
            statement["Action"].remove("s3:DeleteObject")
    bucket.allow(rights)
    platform.back_up()

    output = platform.back_up()

    # It is checked without a lock, which the key could not remove again.
    assert "could not be checked" not in output
    assert platform.run("check")[0] == 0
    assert "The backup is made, but old ones could not be removed" in output
    assert "The key may not delete files. Give it the right s3:DeleteObject" in output
    assert len(platform.listed()) == 2

    bucket.allow(policy(bucket.name, FOLDER))
    # The locks that restic could not remove go once they are half an hour old.
    platform.shim("restic", when="unlock*", before='set -- "$@" --remove-all')
    output = platform.back_up()

    assert output.count("Removed the backup of") == 2
    assert len(platform.listed()) == 1
    assert not any("/locks/" in key for key in bucket.contents())


def test_a_file_that_is_gone_from_the_storage_fails_the_check(
    platform: Platform, bucket: Bucket
) -> None:
    platform.back_up()
    data = {key: size for key, size in bucket.contents().items() if "/data/" in key}
    key = max(data, key=data.__getitem__)
    bucket.root.delete_object(Bucket=bucket.name, Key=key)
    before = bucket.contents()

    code, output = platform.run("check")

    assert code == 1, output
    assert "The check found damage" in output
    assert key.rpartition("/")[2] in output
    assert bucket.contents() == before


def test_a_region_is_found_when_the_key_may_not_ask_for_it() -> None:
    class Storage(BaseHTTPRequestHandler):
        """Refuses requests signed for another region, and names its own, as Amazon does."""

        def do_GET(self) -> None:
            if "/eu-test-1/s3/" in self.headers["Authorization"]:
                status, answer = 200, "<ListBucketResult></ListBucketResult>"
            else:
                status = 400
                answer = (
                    "<Error><Code>AuthorizationHeaderMalformed</Code>"
                    "<Region>eu-test-1</Region></Error>"
                )
            self.send_response(status)
            self.end_headers()
            self.wfile.write(answer.encode())

    with server(Storage) as address:
        restic, empty = S3(S3Settings(address, "a-bucket", "", "key", "secret")).look()

    assert (restic.region, empty) == ("eu-test-1", True)


def test_what_a_destination_holds_is_never_started_over(platform: Platform, bucket: Bucket) -> None:
    bucket.put(f"{FOLDER}/photos/cow.jpg", b"a cow")
    assert f"{platform.destination} holds other files, and no backups" in refused(platform, "now")
    bucket.empty()

    platform.back_up()
    before = bucket.contents()
    platform.env["RESTIC_PASSWORD"] = "another-password"
    for command in ("now", "list"):
        assert "were made with another recovery password" in refused(platform, command)
    assert bucket.contents() == before
    platform.env["RESTIC_PASSWORD"] = RECOVERY_PASSWORD

    bucket.empty()
    assert f"{platform.destination} is empty, but held backups before" in refused(platform, "now")
    assert bucket.contents() == {}


# --- Settings that cannot be right ---

RIGHT = {
    "BACKUP_FOLDER": "",
    "BACKUP_S3_ENDPOINT": ENDPOINT,
    "BACKUP_S3_BUCKET": "a-bucket",
    "AWS_ACCESS_KEY_ID": "the-access-key",
    "AWS_SECRET_ACCESS_KEY": "the-secret-key",
}


@pytest.mark.parametrize(
    ("wrong", "said"),
    [
        ({"BACKUP_FOLDER": "/mnt/disk"}, "are both in .env"),
        (
            {"BACKUP_S3_ENDPOINT": "", "BACKUP_S3_BUCKET": "", "AWS_SECRET_ACCESS_KEY": ""},
            "needs BACKUP_S3_ENDPOINT, BACKUP_S3_BUCKET and BACKUP_S3_SECRET_KEY in .env",
        ),
        ({"BACKUP_S3_ENDPOINT": "s3:9000"}, "BACKUP_S3_ENDPOINT in .env must be the address"),
        (
            {"BACKUP_S3_ENDPOINT": "http://the-access-key:the-secret-key@s3:9000"},
            "BACKUP_S3_ENDPOINT in .env must be the address",
        ),
        ({"BACKUP_S3_ENDPOINT": f"{ENDPOINT}/a-bucket"}, "without the bucket"),
        ({"BACKUP_S3_BUCKET": "a-bucket/folder"}, "BACKUP_S3_BUCKET in .env must be the name"),
        ({"BACKUP_S3_FOLDER": "a/../b"}, "BACKUP_S3_FOLDER in .env must be a folder"),
    ],
)
def test_settings_that_cannot_be_right_are_named(
    platform: Platform, wrong: dict[str, str], said: str
) -> None:
    platform.env |= RIGHT | wrong

    for command in ("now", "list"):
        code, output = platform.run(command)
        assert code == 1
        assert output.startswith("Error: ")
        assert said in output
        assert "the-secret-key" not in output

    # The service says it in its log, and stays up.
    service = platform.start("serve")
    assert service.stdout is not None
    logged = service.stdout.readline()
    assert logged.startswith("Backups cannot be made: ")
    assert said in logged
    assert "the-secret-key" not in logged
    assert service.poll() is None
    service.send_signal(signal.SIGTERM)
    service.wait(timeout=5)


# --- A lost connection ---


def test_a_lost_connection_ends_the_backup_and_the_next_one_uses_what_was_sent(
    platform: Platform, bucket: Bucket, line: Line
) -> None:
    write(RUSTFS / "bucket" / "large.parquet", os.urandom(LARGE))
    platform.shim("restic", when="*part:postgres*", before=platform.pause("half"))
    backup = platform.start("now")
    platform.wait_for("half")
    sent = sum(bucket.contents().values())
    assert sent > LARGE
    # While PostgreSQL's copy is sent.
    line.cut(after=1_000_000)
    platform.resume("half")
    lost = time.monotonic()
    output, _ = backup.communicate(timeout=60)

    assert line.is_cut
    assert backup.returncode == 1
    assert "Error: The connection to the backup destination was lost" in output
    assert "The next backup uses what this one stored" in output
    assert time.monotonic() - lost < 30

    line.mend()
    assert platform.listed() == []
    (platform.shims / "restic").unlink()
    platform.back_up()
    assert sum(bucket.contents().values()) - sent < LARGE / 2
    assert len(platform.listed()) == 1
    large = platform.restore() / "rustfs" / "bucket" / "large.parquet"
    assert large.read_bytes() == (RUSTFS / "bucket" / "large.parquet").read_bytes()


def test_a_backup_survives_a_short_loss_of_the_connection(platform: Platform, line: Line) -> None:
    platform.patience = 30
    platform.shim("restic", when="*part:postgres*", before=platform.pause("half"))
    backup = platform.start("now")
    platform.wait_for("half")
    line.cut(after=1_000_000)
    platform.resume("half")
    while not line.is_cut:
        time.sleep(0.01)
    time.sleep(2)
    line.mend()
    output, _ = backup.communicate(timeout=60)

    assert backup.returncode == 0, output
    assert len(platform.listed()) == 1


def test_list_does_not_wait_long_for_a_lost_connection(platform: Platform, line: Line) -> None:
    platform.back_up()
    platform.shim("restic", when="*snapshots*", before=platform.pause("asked"))
    listing = platform.start("list")
    platform.wait_for("asked")
    line.cut()
    platform.resume("asked")
    output, _ = listing.communicate(timeout=30)

    assert listing.returncode == 1
    assert "Error: The connection to the backup destination was lost" in output
    assert "The next backup" not in output


def test_an_address_that_never_answers_is_not_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backup.s3.TIMEOUT", 0.2)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        address = f"http://127.0.0.1:{silent.getsockname()[1]}"
        with pytest.raises(BackupError, match=f"{address} cannot be reached: it does not answer"):
            S3(S3Settings(address, "a-bucket", "", "key", "secret")).look()
