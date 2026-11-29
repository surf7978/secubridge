import pytest

from backend.password_hash import hash_password, verify_password


def test_password_hash_uses_unique_salts_and_verifies():
    first = hash_password("예시-password-17")
    second = hash_password("예시-password-17")
    assert first != second
    assert "예시-password-17" not in first
    assert verify_password("예시-password-17", first)
    assert not verify_password("incorrect", first)


@pytest.mark.parametrize("stored", ["", "scrypt$1$8$1$foo$bar", "scrypt$16384$8$1$***$bad", None])
def test_invalid_stored_hash_is_rejected(stored):
    assert not verify_password("test", stored)


@pytest.mark.parametrize("password", ["", "a" * 1025, None, "\ud800"])
def test_invalid_password_is_rejected(password):
    with pytest.raises(ValueError):
        hash_password(password)
    assert not verify_password(password, "bad")
