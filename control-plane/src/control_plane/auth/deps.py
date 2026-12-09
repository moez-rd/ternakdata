from typing import Annotated

from fastapi import Depends, Request

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import Principal


def get_authenticator(request: Request) -> Authenticator:
    return request.app.state.runtime.authenticator


AuthenticatorDep = Annotated[Authenticator, Depends(get_authenticator)]


async def get_principal(request: Request, authenticator: AuthenticatorDep) -> Principal:
    """The caller. Every API endpoint except health needs one (see main.create_app).

    Opens its own short-lived database session so admission or token `last_used_at`
    commits stay isolated from the endpoint's business transaction.
    """
    async with request.app.state.runtime.open_db() as db:
        return await authenticator.authenticate(request, db)


PrincipalDep = Annotated[Principal, Depends(get_principal)]
