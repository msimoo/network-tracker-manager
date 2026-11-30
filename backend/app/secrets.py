"""Envelope encryption for stored collector credentials.

SNMPv3 keys are secret material, so they never sit in the database as text and
never travel back through the API. A profile stores one encrypted token holding
the auth and privacy keys; the key that protects it is derived from
``ADNMS_SECRET_KEY``.

The key is deliberately required rather than optional: an installation that
cannot encrypt must not silently store plaintext credentials.
"""

import json
from base64 import urlsafe_b64encode
from hashlib import sha256

from cryptography.fernet import Fernet, InvalidToken


class SecretBoxError(Exception):
    """Raised when a credential cannot be sealed or opened."""


def _fernet(settings) -> Fernet:
    key = settings.secret_key
    if key is None:
        raise SecretBoxError("ADNMS_SECRET_KEY is not configured")
    raw = key.get_secret_value().encode("utf-8")
    if len(raw) < 32:
        raise SecretBoxError("ADNMS_SECRET_KEY must contain at least 32 characters")
    # Derive a fixed-length Fernet key from the configured passphrase.
    return Fernet(urlsafe_b64encode(sha256(raw).digest()))


def encrypt_secrets(settings, payload: dict[str, str]) -> str:
    token = _fernet(settings).encrypt(json.dumps(payload, sort_keys=True).encode("utf-8"))
    return token.decode("ascii")


def decrypt_secrets(settings, token: str) -> dict[str, str]:
    try:
        raw = _fernet(settings).decrypt(token.encode("ascii"))
    except InvalidToken as error:
        raise SecretBoxError(
            "Stored credential cannot be decrypted with the configured key"
        ) from error
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise SecretBoxError("Stored credential is malformed")
    return {str(key): str(value) for key, value in data.items()}


def available(settings) -> bool:
    """True when a usable key is configured, without raising."""
    try:
        _fernet(settings)
    except SecretBoxError:
        return False
    return True
