"""Password account logic; persistence and transport are deliberately injected."""
from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Protocol

from backend.password_hash import hash_password, verify_password
from backend.services.account_sessions import AccountSessions

_USERNAME = re.compile(r"[a-z0-9_]{4,32}\Z")
_EMAIL = re.compile(r"[^\s@]{1,64}@[^\s@]{1,189}\Z")


class AccountStore(Protocol):
    def username_exists(self, username: str) -> bool: ...
    def create_account(self, subject: str, username: str, password_hash: str, email: str, nickname: str | None = None) -> bool: ...
    def find_credentials(self, username: str) -> tuple[str, str] | None: ...


def valid_username(value: str) -> bool:
    return isinstance(value, str) and _USERNAME.fullmatch(value) is not None


class PasswordAccounts:
    def __init__(self, store: AccountStore, sessions: AccountSessions, dummy_hash: str):
        self.store, self.sessions, self.dummy_hash = store, sessions, dummy_hash

    def username_available(self, username: str) -> bool:
        if not valid_username(username):
            raise ValueError("INVALID_USERNAME")
        return not self.store.username_exists(username)

    def register(self, username: str, password: str, email: str, nickname: str | None = None) -> bool:
        if not valid_username(username):
            raise ValueError("INVALID_USERNAME")
        if not isinstance(password, str) or not 10 <= len(password) <= 256:
            raise ValueError("INVALID_PASSWORD")
        if not isinstance(email, str) or len(email) > 254 or not _EMAIL.fullmatch(email):
            raise ValueError("INVALID_EMAIL")
        if nickname is not None:
            from backend.services.password_nicknames import nickname_value
            nickname = nickname_value(nickname)
            return self.store.create_account(str(uuid.uuid4()), username, hash_password(password), email, nickname)
        return self.store.create_account(str(uuid.uuid4()), username, hash_password(password), email)

    def login(self, username: str, password: str, keep: bool = False) -> str | None:
        credentials = self.store.find_credentials(username) if valid_username(username) else None
        matched = verify_password(password, credentials[1] if credentials else self.dummy_hash)
        if not credentials or not matched:
            return None
        return self.sessions.issue(credentials[0], timedelta(days=30) if keep else timedelta(hours=12))

    def logout(self, token: str) -> None:
        self.sessions.revoke(token)
