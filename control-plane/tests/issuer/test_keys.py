"""The issuer's signing keys: made, published ahead, rotated, and kept until no token
needs them."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest
from joserfc import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.issuer.keys import KeyPolicy, KeyRing
from control_plane.issuer.models import SigningKey
from control_plane.issuer.service import InvalidTokenError, Issuer
from control_plane.sealing import SecretBox
from tests.conftest import ISSUER_URL

pytestmark = pytest.mark.anyio

POLICY = KeyPolicy(
    rotation=timedelta(days=7),
    publish_ahead=timedelta(hours=1),
    max_token_lifetime=timedelta(days=1),
)
# In the past, so the keys made in the tests sign by now.
START = datetime.now(UTC) - timedelta(days=30)


def key_ring(session: AsyncSession, secret_box: SecretBox) -> KeyRing:
    return KeyRing(lambda: nullcontext(session), secret_box, POLICY)


def kids(keys: KeyRing) -> list[str]:
    return [key.kid for key in keys.keys]


async def test_the_first_key_signs_at_once(session: AsyncSession, secret_box: SecretBox) -> None:
    keys = key_ring(session, secret_box)

    await keys.refresh(START)
    await keys.refresh(START + timedelta(minutes=5))

    (key,) = keys.keys
    assert keys.signing_key(START)[0] == key.kid
    assert keys.jwks() == {"keys": [key.public_jwk]}
    assert {"kty", "kid", "alg", "n", "e"} <= set(key.public_jwk)
    assert "d" not in key.public_jwk


async def test_the_private_key_is_kept_sealed(session: AsyncSession, secret_box: SecretBox) -> None:
    await key_ring(session, secret_box).refresh(START)

    (row,) = await session.scalars(select(SigningKey))

    assert b"PRIVATE KEY" not in row.private_key


async def test_a_new_key_is_published_before_it_signs(
    session: AsyncSession, secret_box: SecretBox
) -> None:
    keys = key_ring(session, secret_box)
    await keys.refresh(START)
    (first,) = kids(keys)
    due = START + POLICY.rotation - POLICY.publish_ahead

    await keys.refresh(due - timedelta(minutes=1))
    assert kids(keys) == [first]

    await keys.refresh(due)
    first_again, second = kids(keys)
    assert first_again == first
    # Published, but the old key still signs until the new one's time comes.
    assert keys.signing_key(due)[0] == first
    assert keys.signing_key(due + POLICY.publish_ahead)[0] == second


async def test_an_old_key_stays_published_while_its_tokens_live(
    session: AsyncSession, secret_box: SecretBox
) -> None:
    keys = key_ring(session, secret_box)
    issuer = Issuer(ISSUER_URL, keys)
    await keys.refresh(START)
    old_token = issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=10)).value
    takes_over = START + POLICY.rotation
    await keys.refresh(takes_over - POLICY.publish_ahead)

    await keys.refresh(takes_over)
    assert len(keys.keys) == 2
    assert issuer.verify(old_token, "lakekeeper")["sub"] == "ternakdata"
    new_token = issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=10)).value
    assert jwt.decode(new_token, keys.key_set()).header["kid"] == keys.keys[1].kid

    await keys.refresh(takes_over + POLICY.max_token_lifetime)
    assert len(keys.keys) == 1
    with pytest.raises(InvalidTokenError):
        issuer.verify(old_token, "lakekeeper")
    assert issuer.verify(new_token, "lakekeeper")["sub"] == "ternakdata"


async def test_keys_that_cannot_be_decrypted_are_replaced(
    session: AsyncSession, secret_box: SecretBox
) -> None:
    await key_ring(session, secret_box).refresh(START)
    other_box = SecretBox("another-test-key-that-is-long-enough")
    keys = key_ring(session, other_box)

    await keys.refresh(START + timedelta(hours=1))

    (key,) = keys.keys
    assert keys.signing_key(START + timedelta(hours=1))[0] == key.kid
