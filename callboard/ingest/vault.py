"""Integration secrets are encrypted before they reach the database."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class VaultError(RuntimeError):
    pass


def _fernet(secret_key: str) -> Fernet:
    digest = hashlib.sha256(("integration-vault:" + secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(secret_key: str, plain: str) -> str:
    return _fernet(secret_key).encrypt(plain.encode()).decode()


def unseal(secret_key: str, cipher: str) -> str:
    try:
        return _fernet(secret_key).decrypt(cipher.encode()).decode()
    except InvalidToken as exc:
        # Most likely SECRET_KEY changed after the value was stored.
        raise VaultError("A stored integration secret could not be opened.") from exc
