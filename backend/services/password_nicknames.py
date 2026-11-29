"""Nickname validation and transactional uniqueness without rewriting legacy profiles."""


def nickname_value(value):
    if not isinstance(value, str) or not 2 <= len(value.strip()) <= 10 or any(ord(c) < 32 for c in value):
        raise ValueError('INVALID_DISPLAY_NAME')
    return value.strip()


def nickname_exists(conn, name, subject=None):
    return conn.execute(
        'SELECT 1 FROM public.sb_password_accounts ac '
        'LEFT JOIN public.sb_password_profiles p ON p.subject=ac.subject '
        'WHERE lower(btrim(COALESCE(p.display_name,ac.username)))=lower(%s) '
        'AND (%s::uuid IS NULL OR ac.subject<>%s::uuid) LIMIT 1',
        (name, subject, subject)).fetchone() is not None


def check_nickname_write(conn, name, subject=None):
    # All account creation and profile-name writes share this transaction lock.
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('sb_password_nickname_write'))")
    if nickname_exists(conn, name, subject):
        raise ValueError('NICKNAME_TAKEN')
