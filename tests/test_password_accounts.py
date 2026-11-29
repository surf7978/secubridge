import unittest

from backend.password_hash import hash_password
from backend.services.account_sessions import AccountSessions, SessionRecord
from backend.services.password_accounts import PasswordAccounts


class Store:
    def __init__(self):
        self.accounts, self.sessions = {}, {}

    def username_exists(self, username):
        return username in self.accounts

    def create_account(self, subject, username, password_hash, email):
        if username in self.accounts:
            return False
        self.accounts[username] = (subject, password_hash, email)
        return True

    def find_credentials(self, username):
        row = self.accounts.get(username)
        return row[:2] if row else None

    def create(self, digest, subject, expires_at):
        self.sessions[digest] = SessionRecord(subject, expires_at)

    def find(self, digest):
        return self.sessions.get(digest)

    def revoke(self, digest):
        row = self.sessions.get(digest)
        if row:
            self.sessions[digest] = SessionRecord(row.subject, row.expires_at, True)


class PasswordAccountTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.sessions = AccountSessions(self.store)
        self.accounts = PasswordAccounts(self.store, self.sessions, hash_password('test-dummy-password'))

    def test_registration_login_logout(self):
        self.assertTrue(self.accounts.username_available('member1'))
        self.assertTrue(self.accounts.register('member1', 'long-password', 'a@example.com'))
        self.assertNotIn('long-password', self.store.accounts['member1'][1])
        self.assertFalse(self.accounts.username_available('member1'))
        self.assertFalse(self.accounts.register('member1', 'long-password', 'a@example.com'))
        self.assertIsNone(self.accounts.login('member1', 'wrong-password'))
        self.assertIsNone(self.accounts.login('missing', 'long-password'))
        token = self.accounts.login('member1', 'long-password')
        self.assertEqual(self.sessions.authenticate(token), self.store.accounts['member1'][0])
        self.accounts.logout(token)
        self.assertIsNone(self.sessions.authenticate(token))

    def test_invalid_registration(self):
        for args in [('x', 'long-password', 'a@example.com'), ('member1', 'short', 'a@example.com'), ('member1', 'long-password', 'bad')]:
            with self.assertRaises(ValueError):
                self.accounts.register(*args)
        self.assertFalse(self.store.accounts)


if __name__ == '__main__':
    unittest.main()
