"""PASSWORD_AUTH_ORIGIN에 쉼표로 여러 원점을 지정할 때의 검사. DB는 쓰지 않는다."""
from types import SimpleNamespace

import pytest

from backend.password_auth import PasswordAuth, PasswordError, parse_origins

NUMBERED = "https://proj3-d-179014930688.asia-northeast3.run.app"
HASHED = "https://proj3-d-npjhzxlslq-du.a.run.app"


def request(origin):
    headers = {"origin": origin, "x-secubridge-request": "1", "sec-fetch-site": "same-origin"}
    return SimpleNamespace(headers={k: v for k, v in headers.items() if v is not None})


def test_single_origin_keeps_previous_behavior():
    assert parse_origins(NUMBERED + "/") == (NUMBERED,)


def test_multiple_origins_are_trimmed_and_deduplicated():
    assert parse_origins(f" {NUMBERED}/ , {HASHED},{NUMBERED}") == (NUMBERED, HASHED)


@pytest.mark.parametrize("value", [
    "", " , ",
    f"{NUMBERED},https://proj3-d.example/login",
    f"{NUMBERED},http://proj3-d.example",
    f"{NUMBERED},https://user:pass@proj3-d.example",
    f"http://127.0.0.1:8027,{NUMBERED}",
])
def test_any_invalid_or_mixed_scheme_origin_rejects_the_whole_setting(value):
    with pytest.raises(ValueError, match="INVALID_PASSWORD_AUTH_ORIGIN"):
        parse_origins(value)


def test_check_origin_accepts_each_listed_origin_and_rejects_others():
    auth = PasswordAuth(None, f"{NUMBERED},{HASHED}")
    assert auth.origin == NUMBERED and auth.secure is True
    assert auth.cookie == "__Host-sb_session"
    auth.check_origin(request(NUMBERED))
    auth.check_origin(request(HASHED))
    for origin in ("https://main-d9a2f9e---proj3-d-npjhzxlslq-du.a.run.app", "https://evil.example", None):
        with pytest.raises(PasswordError) as error:
            auth.check_origin(request(origin))
        assert (error.value.status, error.value.code) == (403, "REQUEST_ORIGIN_REJECTED")
