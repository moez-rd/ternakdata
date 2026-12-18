from typing import Any

import pytest
from pydantic import ValidationError

from ternakdata_connectors.s3.models import S3Files, S3Settings, S3Source

SETTINGS = {
    "endpoint_url": "https://files.example.com",
    "bucket": "shop-files",
    "access_key_id": "k",
}


def settings(**change: Any) -> S3Settings:
    return S3Settings.model_validate(SETTINGS | change)


def files(**change: Any) -> S3Files:
    return S3Files.model_validate({"name": "invoices", "mode": "append"} | change)


def test_the_address_is_the_service_and_bucket() -> None:
    assert settings().address() == "https://files.example.com/shop-files"
    assert settings(endpoint_url=None, region="eu-west-1").address() == (
        "https://s3.eu-west-1.amazonaws.com/shop-files"
    )


@pytest.mark.parametrize(
    ("change", "keeps"),
    [
        ({"bucket": "other-bucket"}, True),
        ({"region": "eu-west-1"}, True),
        ({"endpoint_url": "https://FILES.example.com/"}, True),
        ({"endpoint_url": "https://evil.example.com"}, False),
        ({"endpoint_url": "http://files.example.com"}, False),
        ({"endpoint_url": None}, False),
        ({"access_key_id": "other"}, False),
    ],
)
def test_the_secret_stays_with_its_key_and_service(change: dict[str, Any], keeps: bool) -> None:
    assert settings(**change).keeps_secret(settings()) is keeps


@pytest.mark.parametrize(
    "change",
    [
        {"bucket": "Shop_Files"},
        {"bucket": "ab"},
        {"endpoint_url": "https://files.example.com/path"},
        {"endpoint_url": "ftp://files.example.com"},
        {"addressing": "dns"},
        {"access_key_id": ""},
    ],
)
def test_bad_settings_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        settings(**change)


@pytest.mark.parametrize(
    ("prefix", "kept"), [("", ""), ("/invoices/2026/", "invoices/2026"), ("a b/c", "a b/c")]
)
def test_a_prefix_is_kept_as_a_folder(prefix: str, kept: str) -> None:
    assert files(prefix=prefix).prefix == kept


@pytest.mark.parametrize(
    "change",
    [
        {"prefix": "a/../b"},
        {"prefix": "a//b"},
        {"prefix": "a\\b"},
        {"prefix": "a\nb"},
        {"glob": "/abs/*.pdf"},
        {"glob": "../*.pdf"},
        {"glob": ""},
        {"name": "has space"},
        {"mode": "merge"},
    ],
)
def test_bad_files_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        files(**change)


@pytest.mark.parametrize(
    ("glob", "path", "matches"),
    [
        ("**", "a.pdf", True),
        ("**", "2026/a.pdf", True),
        ("**/*.pdf", "a.pdf", True),
        ("**/*.pdf", "2026/01/a.pdf", True),
        ("**/*.pdf", "2026/a.png", False),
        ("*.pdf", "a.pdf", True),
        ("*.pdf", "2026/a.pdf", False),
        ("2026/*", "2026/a.pdf", True),
        ("2026/*", "2025/a.pdf", False),
    ],
)
def test_a_glob_picks_files_below_the_prefix(glob: str, path: str, matches: bool) -> None:
    assert files(glob=glob).matches(path) is matches


def test_a_source_names_each_set_once() -> None:
    with pytest.raises(ValidationError, match="each set of files may be listed once"):
        S3Source.model_validate(
            {"files": [{"name": "a", "mode": "append"}, {"name": "a", "mode": "replace"}]}
        )
