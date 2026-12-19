from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from control_plane.auth.authenticator import Authenticator, UnauthenticatedError
from control_plane.auth.principal import Principal
from control_plane.auth.sessions import SESSION_COOKIE


def get_authenticator(request: Request) -> Authenticator:
    return request.app.state.runtime.authenticator


AuthenticatorDep = Annotated[Authenticator, Depends(get_authenticator)]


async def get_principal(request: Request, authenticator: AuthenticatorDep) -> Principal:
    """The caller. Every API endpoint except health needs one (see main.create_app).

    Opens its own short-lived database session so admission or token `last_used_at`
    commits stay isolated from the endpoint's business transaction.
    """
    try:
        async with request.app.state.runtime.open_db() as db:
            return await authenticator.authenticate_api(
                db,
                authorization=request.headers.get("authorization"),
                session_cookie=request.cookies.get(SESSION_COOKIE),
                method=request.method,
                origin=request.headers.get("origin"),
                base_url=str(request.base_url),
            )
    except UnauthenticatedError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            exc.detail,
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


PrincipalDep = Annotated[Principal, Depends(get_principal)]
