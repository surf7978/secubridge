"""Provider-independent opaque session primitives.

The caller must authenticate the subject before issuing a session. The store must
atomically persist, find and revoke digests; this module never persists tokens.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol

_TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_MAX_LIFETIME = timedelta(days=30)


@dataclass(frozen=True)
class SessionRecord:
    subject: str
    expires_at: datetime
    revoked: bool = False


class SessionStore(Protocol):
    def create(self, digest: bytes, subject: str, expires_at: datetime) -> None: ...
    def find(self, digest: bytes) -> SessionRecord | None: ...
    def revoke(self, digest: bytes) -> None: ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _digest(token: str) -> bytes | None:
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return None
    try:
        raw = base64.b64decode(token + "=", altchars=b"-_", validate=True)
    except ValueError:
        return None
    if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != token:
        return None
    return hashlib.sha256(raw).digest()


class AccountSessions:
    def __init__(self, store: SessionStore, clock: Callable[[], datetime] = _utc_now):
        self._store = store
        self._clock = clock

    def issue(self, authenticated_subject: str, lifetime: timedelta) -> str:
        if (not isinstance(authenticated_subject, str) or not authenticated_subject.strip()
                or len(authenticated_subject) > 128):
            raise ValueError("INVALID_SUBJECT")
        if not isinstance(lifetime, timedelta) or not timedelta(0) < lifetime <= _MAX_LIFETIME:
            raise ValueError("INVALID_LIFETIME")
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("INVALID_CLOCK")
        raw = secrets.token_bytes(32)
        token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        self._store.create(hashlib.sha256(raw).digest(), authenticated_subject, now + lifetime)
        return token

    def authenticate(self, token: str) -> str | None:
        digest = _digest(token)
        if digest is None:
            return None
        record = self._store.find(digest)
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("INVALID_CLOCK")
        if (not isinstance(record, SessionRecord) or record.revoked is not False
                or not isinstance(record.subject, str) or not record.subject.strip()
                or len(record.subject) > 128 or not isinstance(record.expires_at, datetime)
                or record.expires_at.tzinfo is None or record.expires_at.utcoffset() is None
                or record.expires_at <= now):
            return None
        return record.subject

    def revoke(self, token: str) -> None:
        digest = _digest(token)
        if digest is not None:
            self._store.revoke(digest)
