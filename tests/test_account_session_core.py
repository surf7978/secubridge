import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from backend.services.account_sessions import AccountSessions, SessionRecord


class MemoryStore:
    def __init__(self):
        self.rows = {}

    def create(self, digest, subject, expires_at):
        if digest in self.rows:
            raise RuntimeError("duplicate")
        self.rows[digest] = SessionRecord(subject, expires_at)

    def find(self, digest):
        return self.rows.get(digest)

    def revoke(self, digest):
        if digest in self.rows:
            self.rows[digest] = replace(self.rows[digest], revoked=True)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.store = MemoryStore()
        self.sessions = AccountSessions(self.store, lambda: self.now)

    def test_issue_and_validate_without_persisting_token(self):
        one = self.sessions.issue("person-1", timedelta(hours=1))
        two = self.sessions.issue("person-1", timedelta(hours=1))
        self.assertNotEqual(one, two)
        self.assertNotIn(one, self.store.rows)
        self.assertEqual(self.sessions.authenticate(one), "person-1")
        self.assertTrue(all(isinstance(x, bytes) and len(x) == 32 for x in self.store.rows))

    def test_invalid_tampered_and_expired_tokens(self):
        token = self.sessions.issue("person-1", timedelta(minutes=5))
        self.assertIsNone(self.sessions.authenticate(token[:-2] + ("AA" if token[-2:] != "AA" else "BB")))
        for value in ("", "x" * 43, "!" * 43, None):
            self.assertIsNone(self.sessions.authenticate(value))
        self.now += timedelta(minutes=5)
        self.assertIsNone(self.sessions.authenticate(token))

    def test_revoke_is_idempotent_and_isolates_sessions(self):
        first = self.sessions.issue("person-1", timedelta(hours=1))
        second = self.sessions.issue("person-2", timedelta(hours=1))
        self.sessions.revoke(first)
        self.sessions.revoke(first)
        self.assertIsNone(self.sessions.authenticate(first))
        self.assertEqual(self.sessions.authenticate(second), "person-2")

    def test_invalid_lifetime_subject_and_clock(self):
        for value in (timedelta(0), timedelta(days=31), None):
            with self.assertRaises(ValueError):
                self.sessions.issue("person-1", value)
        with self.assertRaises(ValueError):
            self.sessions.issue(" ", timedelta(hours=1))
        self.now = datetime(2026, 1, 1)
        with self.assertRaises(ValueError):
            self.sessions.issue("person-1", timedelta(hours=1))

    def test_store_failure_is_not_authenticated(self):
        class Broken(MemoryStore):
            def find(self, digest):
                raise RuntimeError("unavailable")
        token = self.sessions.issue("person-1", timedelta(hours=1))
        with self.assertRaises(RuntimeError):
            AccountSessions(Broken(), lambda: self.now).authenticate(token)

    def test_create_and_revoke_store_failures_propagate(self):
        class BrokenCreate(MemoryStore):
            def create(self, digest, subject, expires_at):
                raise RuntimeError("unavailable")

        class BrokenRevoke(MemoryStore):
            def revoke(self, digest):
                raise RuntimeError("unavailable")

        with self.assertRaises(RuntimeError):
            AccountSessions(BrokenCreate(), lambda: self.now).issue("person-1", timedelta(hours=1))
        token = self.sessions.issue("person-1", timedelta(hours=1))
        with self.assertRaises(RuntimeError):
            AccountSessions(BrokenRevoke(), lambda: self.now).revoke(token)

    def test_invalid_record_is_not_authenticated(self):
        token = self.sessions.issue("person-1", timedelta(hours=1))
        digest = next(iter(self.store.rows))
        for record in (SessionRecord(" ", self.now + timedelta(hours=1)),
                       SessionRecord("person-1", datetime(2026, 1, 2)),
                       SessionRecord("person-1", self.now + timedelta(hours=1), revoked=True)):
            self.store.rows[digest] = record
            self.assertIsNone(self.sessions.authenticate(token))


if __name__ == "__main__":
    unittest.main()
