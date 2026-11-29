"""화면 보안 헤더(CSP 포함)와 DB 장애 종류 로그를 DB 없이 확인한다."""
import logging

import psycopg
import psycopg.errors
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from backend.db_errors import db_error_kind, log_db_error
from backend.password_auth import PasswordError, install
from backend.password_site import install_pages
from backend.ui_assets import CONTENT_SECURITY_POLICY

ORIGIN = "http://127.0.0.1:8027"


class _NoUserAuth:
    def user(self, _request):
        return None


def _assert_security_headers(response):
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/login", "/signup"])
def test_password_pages_send_csp(path):
    app = FastAPI()
    install(app)
    install_pages(app)
    app.state.password_auth = _NoUserAuth()
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.get(path)
    assert response.status_code == 200
    _assert_security_headers(response)


def test_approval_page_sends_security_headers():
    from backend.main import app

    response = TestClient(app).get("/approval")
    assert response.status_code == 200
    _assert_security_headers(response)


def test_csp_blocks_inline_scripts_and_framing():
    assert "script-src 'self';" in CONTENT_SECURITY_POLICY
    assert "'unsafe-inline'" not in CONTENT_SECURITY_POLICY.split("script-src", 1)[1].split(";", 1)[0]
    assert "frame-ancestors 'none'" in CONTENT_SECURITY_POLICY
    assert "object-src 'none'" in CONTENT_SECURITY_POLICY


@pytest.mark.parametrize(
    "exc, kind",
    [
        (PoolTimeout("couldn't get a connection after 5.00 sec"), "POOL_TIMEOUT"),
        (psycopg.OperationalError("FATAL: (EMAXCONNSESSION) max clients reached in session mode"), "POOLER_MAX_CLIENTS"),
        (psycopg.OperationalError("connection failed: timeout expired"), "CONNECT_TIMEOUT"),
        (psycopg.errors.UndefinedTable("x"), "UNDEFINED_TABLE"),
        (psycopg.errors.TooManyConnections("x"), "TOO_MANY_CONNECTIONS"),
        (psycopg.errors.InvalidTextRepresentation("x"), "SQLSTATE_22P02"),
        (psycopg.OperationalError("something new"), "OTHER"),
        (None, "UNKNOWN"),
    ],
)
def test_db_error_kind(exc, kind):
    assert db_error_kind(exc) == kind


def test_log_db_error_follows_suppressed_context_without_message(caplog):
    secret_text = "password authentication failed for user secret_user host db.internal"
    try:
        try:
            raise psycopg.OperationalError("FATAL: (EMAXCONNSESSION) " + secret_text)
        except psycopg.Error:
            raise PasswordError(503, "ACCOUNT_STORAGE_UNAVAILABLE") from None
    except PasswordError as wrapped:
        with caplog.at_level(logging.WARNING, logger="backend.db_errors"):
            log_db_error(wrapped.code, wrapped)
    assert "code=ACCOUNT_STORAGE_UNAVAILABLE kind=POOLER_MAX_CLIENTS error_type=OperationalError" in caplog.text
    assert "secret_user" not in caplog.text and "db.internal" not in caplog.text


def test_log_db_error_ignores_non_db_errors(caplog):
    with caplog.at_level(logging.WARNING, logger="backend.db_errors"):
        log_db_error("ACCOUNT_STORAGE_UNAVAILABLE", ValueError("not a db error"))
        log_db_error("ACCOUNT_STORAGE_UNAVAILABLE", None)
    assert caplog.text == ""


def test_password_503_handler_logs_db_kind(caplog):
    app = FastAPI()
    install(app)

    @app.get("/boom")
    def boom():
        try:
            raise PoolTimeout("couldn't get a connection")
        except PoolTimeout:
            raise PasswordError(503, "ACCOUNT_STORAGE_UNAVAILABLE") from None

    with caplog.at_level(logging.WARNING, logger="backend.db_errors"):
        response = TestClient(app).get("/boom")
    assert response.status_code == 503
    assert response.json() == {"code": "ACCOUNT_STORAGE_UNAVAILABLE"}
    assert "kind=POOL_TIMEOUT" in caplog.text
