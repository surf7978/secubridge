import pytest
from psycopg.conninfo import conninfo_to_dict

from backend.services.personal_database import personal_database_url


def test_personal_database_password_does_not_need_uri_encoding(monkeypatch):
    example_password = "@'\\:!/? # test"
    monkeypatch.setenv("DATABASE_PASSWORD", example_password)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unrelated.example.invalid")

    fields = conninfo_to_dict(personal_database_url())

    assert fields["password"] == example_password
    assert fields["host"] == "aws-2-us-east-1.pooler.supabase.com"
    assert fields["port"] == "5432"
    assert fields["sslmode"] == "require"


def test_personal_database_rejects_legacy_url_for_another_database(monkeypatch):
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unrelated.example.invalid")
    with pytest.raises(RuntimeError, match="^DATABASE_PASSWORD_REQUIRED$"):
        personal_database_url()


def test_legacy_key_accepts_the_same_database_or_a_raw_password(monkeypatch):
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    raw = "dummy!a@b#test"
    monkeypatch.setenv("DATABASE_URL", raw)
    assert conninfo_to_dict(personal_database_url())["password"] == raw
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://postgres.vpijscubgtxboelyogbk:dummy%21a%40b%23test"
        "@aws-2-us-east-1.pooler.supabase.com:5432/postgres",
    )
    assert conninfo_to_dict(personal_database_url())["password"] == raw
