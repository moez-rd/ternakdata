"""Error categories raised by services, and their mapping to HTTP responses.

Services raise these without knowing about HTTP; only `register_error_handlers`
decides which status code each category becomes.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base class. The message is shown to API clients, so keep secrets out of it."""


class NotFoundError(AppError):
    pass


class ForbiddenError(AppError):
    """The caller may see this, but not do this: e.g. a member trying what only owners may."""


class ConflictError(AppError):
    """The request clashes with the current state, e.g. a slug that is already taken."""


class InvalidRequestError(AppError):
    """The request is well-formed but not allowed, e.g. a wrong delete confirmation."""


class UpstreamError(AppError):
    """A system we depend on (catalog server, storage, ...) failed or is unreachable."""


STATUS_CODES: dict[type[AppError], int] = {
    NotFoundError: 404,
    ForbiddenError: 403,
    ConflictError: 409,
    InvalidRequestError: 400,
    UpstreamError: 502,
}


async def handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    status_code = next(
        (code for error, code in STATUS_CODES.items() if isinstance(exc, error)), 500
    )
    # Same shape as FastAPI's own errors: {"detail": ...}.
    return JSONResponse({"detail": str(exc)}, status_code=status_code)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)
