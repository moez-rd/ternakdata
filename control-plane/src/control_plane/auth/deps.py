from typing import Annotated

from fastapi import Depends, Request

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import Principal
from control_plane.db import SessionDep


def get_authenticator(request: Request) -> Authenticator:
    return request.app.state.authenticator


AuthenticatorDep = Annotated[Authenticator, Depends(get_authenticator)]


async def get_principal(
    request: Request, db: SessionDep, authenticator: AuthenticatorDep
) -> Principal:
    """The caller. Every API endpoint except health needs one (see main.create_app)."""
    return await authenticator.authenticate(request, db)


PrincipalDep = Annotated[Principal, Depends(get_principal)]
