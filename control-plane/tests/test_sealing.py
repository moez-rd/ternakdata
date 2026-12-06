import pytest

from control_plane.sealing import SecretBox

KEY = "a-test-key-that-is-long-enough-to-use"


def test_roundtrip() -> None:
    box = SecretBox(KEY)

    sealed = box.seal({"password": "s3cret"}, b"row-1")

    assert b"s3cret" not in sealed
    assert box.open(sealed, b"row-1") == {"password": "s3cret"}


def test_same_secret_seals_differently_each_time() -> None:
    box = SecretBox(KEY)

    assert box.seal({"password": "x"}, b"row-1") != box.seal({"password": "x"}, b"row-1")


@pytest.mark.parametrize(
    ("box", "context"),
    [(SecretBox(KEY), b"row-2"), (SecretBox(KEY + "-other"), b"row-1")],
    ids=["another row", "another key"],
)
def test_opens_only_with_its_key_and_row(box: SecretBox, context: bytes) -> None:
    sealed = SecretBox(KEY).seal({"password": "s3cret"}, b"row-1")

    with pytest.raises(ValueError, match="Cannot decrypt"):
        box.open(sealed, context)


def test_changed_bytes_do_not_open() -> None:
    box = SecretBox(KEY)
    sealed = bytearray(box.seal({"password": "s3cret"}, b"row-1"))
    sealed[-1] ^= 1

    with pytest.raises(ValueError, match="Cannot decrypt"):
        box.open(bytes(sealed), b"row-1")


def test_short_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        SecretBox("too-short")
