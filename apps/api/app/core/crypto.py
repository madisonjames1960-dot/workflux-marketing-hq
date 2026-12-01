"""Encryption for secrets stored in the database (AES-256-GCM).

Stored format: "v1:<base64 nonce + ciphertext>". The "v1" prefix lets us rotate keys later.
`context` binds a value to its owner (e.g. the user id), so an encrypted value copied onto
another row will not decrypt.
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

PREFIX = "v1:"


class DecryptionError(Exception):
    pass


def _key() -> AESGCM:
    return AESGCM(base64.b64decode(get_settings().data_encryption_key))


def encrypt(plaintext: str, context: str) -> str:
    nonce = os.urandom(12)
    sealed = _key().encrypt(nonce, plaintext.encode(), context.encode())
    return PREFIX + base64.b64encode(nonce + sealed).decode()


def decrypt(stored: str, context: str) -> str:
    if not stored.startswith(PREFIX):
        raise DecryptionError("Unknown encryption format")
    raw = base64.b64decode(stored[len(PREFIX) :])
    try:
        return _key().decrypt(raw[:12], raw[12:], context.encode()).decode()
    except InvalidTag as exc:
        raise DecryptionError("Value could not be decrypted") from exc
