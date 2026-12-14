"""Text files: UTF-8, kept as written."""

from control_plane.errors import InvalidRequestError


class InvalidFileContentError(InvalidRequestError):
    """Content its file type cannot save."""


def decode(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        raise InvalidFileContentError("A text file must be UTF-8") from None


def normalize(content: bytes) -> bytes:
    decode(content)
    return content
