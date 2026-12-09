"""Encrypts secrets the control plane keeps for users, such as connection passwords.

AES-256-GCM, with a key derived from the SECRETS_ENCRYPTION_KEY setting. Each sealed
value is bound to the row it belongs to (`context`), so it cannot be copied to another
row and opened there.
"""

import hashlib
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from control_plane.errors import UnreadableSecretError

NONCE_BYTES = 12


class SecretBox:
    def __init__(self, key: str) -> None:
        if len(key) < 32:
            raise ValueError("The encryption key must be at least 32 characters")
        # The setting is a long random string; SHA-256 turns it into a 256-bit key.
        self._aead = AESGCM(hashlib.sha256(key.encode()).digest())

    def seal(self, secrets: dict[str, str], context: bytes) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, json.dumps(secrets).encode(), context)

    def open(self, sealed: bytes, context: bytes) -> dict[str, str]:
        """The secrets. Raises ValueError when the key or the context is not the one they
        were sealed with, or the bytes were changed."""
        nonce, ciphertext = sealed[:NONCE_BYTES], sealed[NONCE_BYTES:]
        try:
            plain = self._aead.decrypt(nonce, ciphertext, context)
        except InvalidTag:
            raise ValueError("Cannot decrypt: wrong key, or not sealed for this row") from None
        return json.loads(plain)

    def open_for(self, sealed: bytes, context: bytes, what: str) -> dict[str, str]:
        """Like `open`, raising `UnreadableSecretError` (409) naming `what` when decryption
        fails."""
        try:
            return self.open(sealed, context)
        except ValueError:
            raise UnreadableSecretError(f"{what} cannot be decrypted: enter it again") from None
