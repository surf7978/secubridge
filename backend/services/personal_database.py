"""Build libpq connection parameters from the personal Modal DB secret."""

import os

from psycopg.conninfo import make_conninfo


PROJECT_REF = "vpijscubgtxboelyogbk"
POOLER_HOST = "aws-2-us-east-1.pooler.supabase.com"


def personal_database_url() -> str:
    password = os.environ.get("DATABASE_PASSWORD") or _migrated_password()
    if not password:
        raise RuntimeError("DATABASE_PASSWORD_REQUIRED")
    return make_conninfo(
        host=POOLER_HOST,
        port=5432,
        dbname="postgres",
        user=f"postgres.{PROJECT_REF}",
        password=password,
        sslmode="require",
        connect_timeout=8,
    )


def _migrated_password() -> str | None:
    """Accept the former key only for this known database during migration."""
    from urllib.parse import unquote, urlsplit

    previous = os.environ.get("DATABASE_URL", "").strip()
    if not previous:
        return None
    if "://" not in previous:
        return previous if "\n" not in previous and "\r" not in previous else None
    try:
        parsed = urlsplit(previous)
        if (
            parsed.scheme not in ("postgres", "postgresql")
            or parsed.hostname != POOLER_HOST
            or parsed.port not in (None, 5432)
            or parsed.username != f"postgres.{PROJECT_REF}"
            or parsed.path != "/postgres"
        ):
            return None
    except ValueError:
        return None
    return unquote(parsed.password) if parsed.password else None
