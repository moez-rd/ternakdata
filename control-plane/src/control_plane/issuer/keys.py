"""The issuer's signing keys: made, rotated and deleted in PostgreSQL, kept in memory.

A key is published (in the JWKS) from the moment it is made, and signs from `signs_from`
until a newer key takes over. A new key is made `publish_ahead` before it signs, so that
whoever trusts the issuer has fetched it by then (Lakekeeper refetches the JWKS every
hour, and at once for a `kid` it does not know). An old key stays published until every
token it signed has expired.
"""

import logging
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
from joserfc.jwk import KeySet, RSAKey
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import OpenDb
from control_plane.issuer.models import SigningKey
from control_plane.sealing import SecretBox

logger = logging.getLogger(__name__)

ALGORITHM = "RS256"
KEY_BITS = 2048
# Serializes rotation between control plane processes (pg_advisory_xact_lock).
LOCK_ID = 0x7464_6B65_7973  # "tdkeys"


@dataclass(frozen=True)
class KeyPolicy:
    # How long a key signs before the next one takes over.
    rotation: timedelta = timedelta(days=7)
    # How long a new key is published before it signs.
    publish_ahead: timedelta = timedelta(hours=1)
    # The longest a token may live: how long a key stays published after it last signed.
    max_token_lifetime: timedelta = timedelta(days=1)
    # How often each process rotates and reloads the keys. Well below publish_ahead, so
    # every process has a new key before it signs.
    refresh_interval: timedelta = timedelta(minutes=5)


@dataclass(frozen=True)
class LoadedKey:
    kid: str
    signs_from: datetime
    public_jwk: dict[str, Any]
    # None for a key that signs no more: it is only published.
    private: RSAKey | None


class NoSigningKeyError(Exception):
    """The issuer has no key to sign with."""


class KeyRing:
    def __init__(self, open_db: OpenDb, secret_box: SecretBox, policy: KeyPolicy | None = None):
        self.policy = policy or KeyPolicy()
        self._open_db = open_db
        self._secret_box = secret_box
        self._keys: tuple[LoadedKey, ...] = ()

    @property
    def keys(self) -> Sequence[LoadedKey]:
        """Every published key, oldest first."""
        return self._keys

    def signing_key(self, now: datetime | None = None) -> tuple[str, RSAKey]:
        """The `kid` and private key of the newest key that signs by `now`."""
        now = now or datetime.now(UTC)
        for key in reversed(self._keys):
            if key.signs_from <= now and key.private is not None:
                return key.kid, key.private
        raise NoSigningKeyError("The issuer has no signing key: is the database reachable?")

    def key_set(self) -> KeySet:
        """Every published key, to verify tokens with."""
        return KeySet([RSAKey.import_key(key.public_jwk) for key in self._keys])

    def jwks(self) -> dict[str, Any]:
        return {"keys": [key.public_jwk for key in self._keys]}

    async def refresh(self, now: datetime | None = None) -> None:
        """Makes a key when the policy says, deletes those no token needs, and loads the
        rest. Safe in several processes at once."""
        now = now or datetime.now(UTC)
        async with self._open_db() as db:
            await db.execute(select(func.pg_advisory_xact_lock(LOCK_ID)))
            rows = list(await db.scalars(select(SigningKey).order_by(SigningKey.signs_from)))
            rows = await self._replace_unreadable(db, rows, now)
            rows = await self._rotate(db, rows, now)
            rows = await self._delete_unneeded(db, rows, now)
            await db.commit()
        self._keys = tuple(self._load(row, successor, now) for row, successor in _pairs(rows))

    async def keep_refreshing(self) -> None:
        """Refreshes every `refresh_interval`, for as long as the control plane runs."""
        while True:
            await anyio.sleep(self.policy.refresh_interval.total_seconds())
            try:
                await self.refresh()
            except Exception:
                logger.exception("could not refresh the issuer's signing keys")

    async def _rotate(
        self, db: AsyncSession, rows: list[SigningKey], now: datetime
    ) -> list[SigningKey]:
        if not rows:
            # The first key signs at once: nothing trusts the issuer yet.
            return [self._new_key(db, signs_from=now)]
        latest = rows[-1]
        due = latest.signs_from + self.policy.rotation - self.policy.publish_ahead
        if latest.signs_from <= now and due <= now:
            return [*rows, self._new_key(db, signs_from=now + self.policy.publish_ahead)]
        return rows

    async def _delete_unneeded(
        self, db: AsyncSession, rows: list[SigningKey], now: datetime
    ) -> list[SigningKey]:
        """Deletes keys whose last token has expired: their successor has signed for longer
        than any token lives."""
        unneeded = [
            row
            for row, successor in _pairs(rows)
            if successor is not None
            and successor.signs_from + self.policy.max_token_lifetime <= now
        ]
        if unneeded:
            await db.execute(delete(SigningKey).where(SigningKey.id.in_([r.id for r in unneeded])))
        return [row for row in rows if row not in unneeded]

    async def _replace_unreadable(
        self, db: AsyncSession, rows: list[SigningKey], now: datetime
    ) -> list[SigningKey]:
        """Deletes keys that cannot be decrypted (SECRETS_ENCRYPTION_KEY changed), so a new
        one is made that signs at once."""
        unreadable = [row for row in rows if not self._readable(row)]
        if not unreadable:
            return rows
        logger.warning(
            "%d signing key(s) cannot be decrypted with SECRETS_ENCRYPTION_KEY: replaced",
            len(unreadable),
        )
        await db.execute(delete(SigningKey).where(SigningKey.id.in_([r.id for r in unreadable])))
        return [row for row in rows if row not in unreadable]

    def _new_key(self, db: AsyncSession, signs_from: datetime) -> SigningKey:
        kid = secrets.token_urlsafe(16)
        key = RSAKey.generate_key(
            KEY_BITS, parameters={"kid": kid, "alg": ALGORITHM, "use": "sig"}, private=True
        )
        row = SigningKey(
            id=kid,
            public_jwk=key.as_dict(private=False),
            private_key=self._secret_box.seal(
                {"pem": key.as_pem(private=True).decode()}, _context(kid)
            ),
            signs_from=signs_from,
        )
        db.add(row)
        logger.info("made signing key %s, signing from %s", kid, signs_from.isoformat())
        return row

    def _readable(self, row: SigningKey) -> bool:
        try:
            self._secret_box.open(row.private_key, _context(row.id))
        except ValueError:
            return False
        return True

    def _load(self, row: SigningKey, successor: SigningKey | None, now: datetime) -> LoadedKey:
        retired = successor is not None and successor.signs_from <= now
        private = None
        if not retired:
            pem = self._secret_box.open(row.private_key, _context(row.id))["pem"]
            private = RSAKey.import_key(
                pem, parameters={"kid": row.id, "alg": ALGORITHM, "use": "sig"}
            )
        return LoadedKey(
            kid=row.id, signs_from=row.signs_from, public_jwk=row.public_jwk, private=private
        )


def _pairs(rows: list[SigningKey]) -> list[tuple[SigningKey, SigningKey | None]]:
    """Each key with the one after it, which takes over from it."""
    return list(zip(rows, [*rows[1:], None], strict=True))


def _context(kid: str) -> bytes:
    return f"signing_keys:{kid}".encode()
