"""Password hashing primitives for a future local account flow.

This module does not issue sessions or connect the existing authentication paths.
"""
import base64
import binascii
import hashlib
import secrets

_N, _R, _P = 16384, 8, 1
_SALT_BYTES, _KEY_BYTES = 16, 32
_MAX_PASSWORD_BYTES = 1024


def _password_bytes(password: str) -> bytes:
    if not isinstance(password, str):
        raise ValueError("Invalid password")
    try:
        data = password.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Invalid password") from exc
    if not data or len(data) > _MAX_PASSWORD_BYTES:
        raise ValueError("Invalid password")
    return data


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def hash_password(password: str) -> str:
    data = _password_bytes(password)
    salt = secrets.token_bytes(_SALT_BYTES)
    key = hashlib.scrypt(data, salt=salt, n=_N, r=_R, p=_P, dklen=_KEY_BYTES)
    return f"scrypt${_N}${_R}${_P}${_encode(salt)}${_encode(key)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        data = _password_bytes(password)
        if not isinstance(encoded, str) or len(encoded) > 256:
            return False
        algorithm, n, r, p, salt_text, key_text = encoded.split("$")
        if (algorithm, n, r, p) != ("scrypt", str(_N), str(_R), str(_P)):
            return False
        salt, expected = _decode(salt_text), _decode(key_text)
        if len(salt) != _SALT_BYTES or len(expected) != _KEY_BYTES:
            return False
        actual = hashlib.scrypt(data, salt=salt, n=_N, r=_R, p=_P, dklen=_KEY_BYTES)
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeEncodeError, binascii.Error):
        return False
