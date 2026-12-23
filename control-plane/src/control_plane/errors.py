"""Error categories raised by services, and their mapping to HTTP responses.

Services raise these without knowing about HTTP; only `register_error_handlers`
decides which status code each category becomes.
"""

from typing import ClassVar

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base class. The message is shown to API clients, so keep secrets out of it."""

    status_code: ClassVar[int] = 500


class NotFoundError(AppError):
    status_code = 404


class ForbiddenError(AppError):
    """The caller may see this, but not do this: e.g. a member trying what only owners may."""

    status_code = 403


class ConflictError(AppError):
    """The request clashes with the current state, e.g. a name that is already taken."""

    status_code = 409


class NameTakenError(ConflictError):
    """The name is another one's. The answer names the `field` of the request that gave it,
    so that a form can show the message there."""

    def __init__(self, message: str, *, field: str = "display_name") -> None:
        super().__init__(message)
        self.field = field


class UnreadableSecretError(ConflictError):
    """A saved secret cannot be decrypted because SECRETS_ENCRYPTION_KEY changed."""


class InvalidRequestError(AppError):
    """The request is well-formed but not allowed, e.g. a wrong delete confirmation."""

    status_code = 400


class TooLargeError(AppError):
    """Content past a configured size limit."""

    status_code = 413


class UpstreamError(AppError):
    """A system we depend on (catalog server, storage, ...) failed or is unreachable."""

    status_code = 502


async def handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    status_code = exc.status_code if isinstance(exc, AppError) else 500
    # Same shape as FastAPI's own errors: {"detail": ...}.
    body = {"detail": str(exc)}
    if isinstance(exc, NameTakenError):
        body["field"] = exc.field
    return JSONResponse(body, status_code=status_code)


async def handle_invalid_body(request: Request, exc: Exception) -> JSONResponse:
    """As FastAPI does, but without repeating what was sent: it may hold a secret."""
    assert isinstance(exc, RequestValidationError)
    problems = [{k: v for k, v in error.items() if k != "input"} for error in exc.errors()]
    return JSONResponse({"detail": jsonable_encoder(problems)}, status_code=422)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, handle_invalid_body)
    app.add_exception_handler(AppError, handle_app_error)
