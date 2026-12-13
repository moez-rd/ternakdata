import uuid

import pytest

from control_plane.volumes.paths import (
    InvalidVolumePathError,
    VolumePath,
    check_file,
    check_folder,
    object_key,
)

VOLUME = uuid.UUID("01900000-0000-7000-8000-000000000001")

ESCAPES = [
    "..",
    "../other",
    "a/../../b",
    "a/./b",
    ".",
    "a//b",
    "/etc/passwd",
    "a\\b",
    "..\\b",
    "a/\x00b",
    "a/\nb",
    "a/\x7fb",
    "a/\x85b",
    # Percent-encoded, once and twice.
    "%2e%2e/b",
    "a/%2E%2E/b",
    "%2fetc",
    "a%2f..%2fb",
    "a%5cb",
    "a/%00b",
    "%252e%252e/b",
    "",
]


@pytest.mark.parametrize("path", ESCAPES)
def test_a_file_path_that_could_leave_its_volume_is_refused(path: str) -> None:
    with pytest.raises(InvalidVolumePathError):
        check_file(path)


@pytest.mark.parametrize("path", [p for p in ESCAPES if p])
def test_a_folder_path_that_could_leave_its_volume_is_refused(path: str) -> None:
    with pytest.raises(InvalidVolumePathError):
        check_folder(path)


@pytest.mark.parametrize(
    "path", ["a.csv", "raw/2026/12/orders.parquet", "with space/ü.txt", "a..b", "...txt", "%41"]
)
def test_ordinary_file_paths_pass(path: str) -> None:
    assert check_file(path) == path


@pytest.mark.parametrize(
    ("path", "folder"), [("", ""), ("/", ""), ("a", "a/"), ("a/b/", "a/b/"), ("a/b", "a/b/")]
)
def test_folders_end_with_one_slash(path: str, folder: str) -> None:
    assert check_folder(path) == folder


def test_a_folder_is_not_a_file() -> None:
    with pytest.raises(InvalidVolumePathError, match="folder"):
        check_file("a/")


def test_paths_are_capped_below_the_key_limit() -> None:
    with pytest.raises(InvalidVolumePathError, match="900 bytes"):
        check_file("a" * 901)
    assert check_file("ü" * 450)


def test_keys_sit_under_the_volume() -> None:
    assert object_key(VOLUME, "a/b.csv") == f"volumes/{VOLUME}/a/b.csv"
    assert object_key(VOLUME, "") == f"volumes/{VOLUME}/"


def test_a_logical_path_parses_and_prints_back() -> None:
    parsed = VolumePath.parse("volume://lab/shop_raw/landing/2026/orders.csv")

    assert parsed == VolumePath("lab", "shop_raw", "landing", "2026/orders.csv")
    assert str(parsed) == "volume://lab/shop_raw/landing/2026/orders.csv"
    assert VolumePath.parse("volume://lab/shop_raw/landing").path == ""
    assert VolumePath.parse("volume://lab/shop_raw/landing/raw/").path == "raw/"


@pytest.mark.parametrize(
    "text",
    [
        "s3://lab/shop_raw/landing/a.csv",
        "volume://lab/shop_raw",
        "volume://lab/shop-raw/landing/a.csv",
        "volume://lab/shop_raw/../a.csv",
        "volume://lab/shop_raw/landing/../other/a.csv",
        "volume://lab/shop_raw/landing/%2e%2e/a.csv",
        "volume://lab/shop_raw/landing//a.csv",
    ],
)
def test_a_malformed_logical_path_is_refused(text: str) -> None:
    with pytest.raises(InvalidVolumePathError):
        VolumePath.parse(text)
