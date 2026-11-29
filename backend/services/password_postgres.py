"""PostgreSQL persistence for password accounts and opaque sessions."""
from backend.services.account_sessions import SessionRecord
from hashlib import sha256
from time import time


class PasswordPostgres:
    def __init__(self, pool):
        self.pool = pool

    def username_exists(self, username):
        with self.pool.connection() as conn:
            return conn.execute("SELECT 1 FROM public.sb_password_accounts WHERE username=%s", (username,)).fetchone() is not None

    def create_account(self, subject, username, password_hash, email, nickname=None):
        from backend.services.password_nicknames import check_nickname_write
        with self.pool.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('sb_password_nickname_write'))")
            if conn.execute('SELECT 1 FROM public.sb_password_accounts WHERE username=%s', (username,)).fetchone():
                return False
            check_nickname_write(conn, nickname or username)
            row = conn.execute(
                "INSERT INTO public.sb_password_accounts (subject, username, password_hash, email) "
                "VALUES (%s,%s,%s,%s) ON CONFLICT (username) DO NOTHING RETURNING subject",
                (subject, username, password_hash, email)).fetchone()
            if row and nickname is not None:
                conn.execute('INSERT INTO public.sb_password_profiles(subject,display_name) VALUES(%s,%s)', (subject, nickname))
            return row is not None

    def find_credentials(self, username):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT subject, password_hash FROM public.sb_password_accounts WHERE username=%s", (username,)).fetchone()
            return (str(row[0]), row[1]) if row else None

    def create(self, digest, subject, expires_at):
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO public.sb_password_sessions (token_hash, subject, expires_at) VALUES (%s,%s,%s)", (digest, subject, expires_at))

    def find(self, digest):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT subject, expires_at, revoked_at FROM public.sb_password_sessions WHERE token_hash=%s", (digest,)).fetchone()
            return SessionRecord(str(row[0]), row[1], row[2] is not None) if row else None

    def revoke(self, digest):
        with self.pool.connection() as conn:
            conn.execute("UPDATE public.sb_password_sessions SET revoked_at=now() WHERE token_hash=%s AND revoked_at IS NULL", (digest,))

    def read_user(self, subject):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT subject, username, email FROM public.sb_password_accounts WHERE subject=%s", (subject,)).fetchone()
            return {"id": str(row[0]), "username": row[1], "email": row[2], "emailVerified": False} if row else None

    def consume_limit(self, key, maximum):
        with self.pool.connection() as conn:
            row = conn.execute(
                "INSERT INTO public.sb_password_limits (key_hash,window_start,attempts) VALUES (%s,%s,1) "
                "ON CONFLICT (key_hash,window_start) DO UPDATE SET attempts=sb_password_limits.attempts+1 "
                "WHERE sb_password_limits.attempts < %s RETURNING attempts",
                (sha256(key.encode()).digest(), int(time()) // 600, maximum)).fetchone()
            return row is not None
