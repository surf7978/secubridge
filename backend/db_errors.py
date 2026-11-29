"""DB 장애를 종류별 고정 코드로만 기록한다.

예외 문구에는 호스트·계정명·SQL 값이 들어갈 수 있어 로그에 남기지 않는다.
알려진 원인(풀러 연결 한도, 표 누락 등)만 고정 코드로 바꾸고 나머지는 SQLSTATE와 예외 이름만 남긴다.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# SQLSTATE → 원인 코드. 운영에서 실제로 겪은 것(연결 한도, 마이그레이션 누락) 위주.
_SQLSTATE_KINDS = {
    "53300": "TOO_MANY_CONNECTIONS",
    "57P01": "SERVER_SHUTDOWN",
    "57P03": "SERVER_STARTING",
    "28P01": "AUTH_FAILED",
    "28000": "AUTH_FAILED",
    "3D000": "DATABASE_NOT_FOUND",
    "42P01": "UNDEFINED_TABLE",
    "42703": "UNDEFINED_COLUMN",
    "40001": "SERIALIZATION_FAILURE",
    "40P01": "DEADLOCK",
    "57014": "QUERY_CANCELED",
}
# 문구 안의 고정 표식만 대조하고, 문구 자체는 밖으로 내보내지 않는다.
_MESSAGE_KINDS = (
    ("EMAXCONNSESSION", "POOLER_MAX_CLIENTS"),
    ("max clients reached", "POOLER_MAX_CLIENTS"),
    ("too many connections", "TOO_MANY_CONNECTIONS"),
    ("timeout expired", "CONNECT_TIMEOUT"),
    ("connection timed out", "CONNECT_TIMEOUT"),
    ("could not translate host name", "DNS_FAILED"),
    ("connection refused", "CONNECTION_REFUSED"),
    ("server closed the connection", "CONNECTION_CLOSED"),
    ("password authentication failed", "AUTH_FAILED"),
)


def db_error_kind(exc: BaseException | None) -> str:
    """예외를 로그용 고정 코드로 바꾼다. 원문 문구는 돌려주지 않는다."""
    if exc is None:
        return "UNKNOWN"
    name = type(exc).__name__
    if name == "PoolTimeout":
        return "POOL_TIMEOUT"
    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(sqlstate, str) and sqlstate in _SQLSTATE_KINDS:
        return _SQLSTATE_KINDS[sqlstate]
    text = str(exc).lower()
    for marker, kind in _MESSAGE_KINDS:
        if marker.lower() in text:
            return kind
    if isinstance(sqlstate, str) and sqlstate.isalnum() and len(sqlstate) == 5:
        return "SQLSTATE_" + sqlstate.upper()
    return "OTHER"


def _root_db_error(exc: BaseException | None) -> BaseException | None:
    """감싼 예외(raise ... from exc / from None)에서 원래 DB 예외를 찾는다."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        module = type(exc).__module__ or ""
        if module.startswith(("psycopg", "psycopg_pool")):
            return exc
        exc = exc.__cause__ or exc.__context__
    return None


def log_db_error(code: str, exc: BaseException | None) -> None:
    """응답 코드와 함께 DB 장애 종류를 한 줄로 남긴다. DB 예외가 아니면 남기지 않는다."""
    root = _root_db_error(exc)
    if root is None:
        return
    logger.warning(
        "db_error code=%s kind=%s error_type=%s sqlstate=%s",
        code,
        db_error_kind(root),
        type(root).__name__,
        getattr(root, "sqlstate", None) or "-",
    )
