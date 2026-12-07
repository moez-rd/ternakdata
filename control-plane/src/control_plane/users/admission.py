"""Who gets in: an identity the IdP vouches for is let in only as a registered user."""

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Identity, Principal
from control_plane.users.models import User, default_name, name_from

logger = logging.getLogger(__name__)


async def admit(
    db: AsyncSession, identity: Identity, platform_admins: frozenset[str]
) -> User | None:
    """The registered user behind an identity, or None: then they may not come in.

    1. A user already bound to this identity (issuer + subject).
    2. Otherwise a user registered by email who has not logged in yet, if the IdP has
       verified that this identity owns the address. The identity is bound to it now.
    3. Otherwise, for an address in PLATFORM_ADMINS, a new platform admin: how the
       first admin gets in.
    """
    user = await db.scalar(
        select(User).where(User.issuer == identity.issuer, User.subject == identity.subject)
    )
    email = identity.email if identity.email_verified else None
    if user is None and email is not None:
        user = await db.scalar(select(User).where(User.email == email, User.subject.is_(None)))
        if user is not None:
            user.issuer, user.subject = identity.issuer, identity.subject
    if user is None and email in platform_admins:
        user = User(email=email, issuer=identity.issuer, subject=identity.subject)
        db.add(user)
    if user is None:
        return None

    # PLATFORM_ADMINS only ever promotes: taking the role away is done in Ternakdata.
    if email in platform_admins:
        user.is_platform_admin = True
    user.username = identity.username
    user.display_name = identity.display_name
    await _name_from_idp(db, user, identity)
    if db.new or db.is_modified(user):
        try:
            await db.commit()
        except IntegrityError:
            # The address belongs to another user, already bound to another identity.
            await db.rollback()
            logger.warning("%s could not be admitted: its email is taken", identity.username)
            return None
    return user


async def _name_from_idp(db: AsyncSession, user: User, identity: Identity) -> None:
    """Names a service account registered by its subject after its IdP username, if free.

    Only while it still has the name made from its subject: once an admin renamed it,
    that name stays.
    """
    if user.subject is None or user.name != default_name(user.subject):
        return
    name = name_from(identity.username)
    if name is not None and await db.scalar(select(User.id).where(User.name == name)) is None:
        user.name = name


def principal_of(user: User, groups: tuple[str, ...]) -> Principal:
    known_as = user.username or user.name or user.email or str(user.id)
    return Principal(
        user_id=user.id,
        username=known_as,
        display_name=user.display_name or known_as,
        email=user.email,
        groups=groups,
        is_platform_admin=user.is_platform_admin,
    )
