"""PostgreSQL-backed user memories, kept out of durable workflow checkpoints."""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from html import escape
from pathlib import Path
import re
from typing import Any

from psycopg import Error as PsycopgError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

MAX_MEMORIES_PER_SCOPE = 20
MAX_MEMORY_ITEMS_IN_PROMPT = 5
MAX_MEMORY_PROMPT_CHARACTERS = 1000
MAX_MEMORY_VALUE_CHARACTERS = 300
# 조 결정 D3(2026-11-12): project_context는 마지막 수정 뒤 90일이 지나면 만료, answer_preference는 만료 없음.
PROJECT_CONTEXT_TTL_DAYS = 90
_MEMORY_KEY_PATTERN = re.compile(r"^[\w-]+$", re.UNICODE)

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.IGNORECASE),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_-]{20,}\b"),
    re.compile(
        r"\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password)"
        r"\s*[:=]\s*[\"']?\S{8,}",
        re.IGNORECASE,
    ),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE),
)
_PII_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"(?<!\d)01[016789][ -]?\d{3,4}[ -]?\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{6}-?[1-4]\d{6}(?!\d)"),
)


class InvalidMemoryValue(ValueError):
    """The value violates the approved memory storage policy."""


class MemoryLimitExceeded(ValueError):
    """A user or project already has the maximum number of memories."""


class MemoryStoreUnavailable(RuntimeError):
    """The PostgreSQL memory store could not complete an operation."""


@dataclass(frozen=True)
class MemoryPrompt:
    text: str = ""
    count: int = 0
    characters: int = 0


def validate_memory_key(key: str) -> str:
    if not isinstance(key, str) or not _MEMORY_KEY_PATTERN.fullmatch(key):
        raise InvalidMemoryValue("MEMORY_KEY_INVALID")
    if len(key) > 128:
        raise InvalidMemoryValue("MEMORY_KEY_INVALID")
    return key


def validate_memory_value(value: str) -> str:
    if not isinstance(value, str):
        raise InvalidMemoryValue("MEMORY_VALUE_INVALID")
    normalized = value.strip()
    if not normalized or len(normalized) > MAX_MEMORY_VALUE_CHARACTERS:
        raise InvalidMemoryValue("MEMORY_VALUE_LENGTH_INVALID")
    if any(ord(character) < 32 for character in normalized):
        raise InvalidMemoryValue("MEMORY_VALUE_INVALID")
    if any(pattern.search(normalized) for pattern in (*_SECRET_PATTERNS, *_PII_PATTERNS)):
        raise InvalidMemoryValue("MEMORY_VALUE_SENSITIVE")
    return normalized


def format_for_prompt(items: list[dict[str, Any]]) -> MemoryPrompt:
    """Format a bounded context block; project entries win on duplicate keys."""
    selected_by_key: dict[str, dict[str, Any]] = {}
    for item in items:
        kind, key, value = item.get("kind"), item.get("key"), item.get("value")
        if (kind not in {"project_context", "answer_preference"}
                or not isinstance(key, str) or not isinstance(value, str)):
            continue
        try:
            key = validate_memory_key(key)
            value = validate_memory_value(value)
        except InvalidMemoryValue:
            continue
        selected = selected_by_key.get(key)
        if selected is None or (
            item["kind"] == "project_context"
            and selected["kind"] == "answer_preference"
        ):
            selected_by_key[key] = {**item, "key": key, "value": value}

    wrapper_size = len("<memory>\n") + len("\n</memory>")
    remaining = MAX_MEMORY_PROMPT_CHARACTERS - wrapper_size
    lines: list[str] = []
    for key, item in selected_by_key.items():
        if len(lines) >= MAX_MEMORY_ITEMS_IN_PROMPT:
            break
        line = (
            f"{item['kind']}/{escape(key, quote=False)}: "
            f"{escape(item['value'], quote=False)}"
        )
        if len(line) > remaining:
            continue
        separator_size = 1 if lines else 0
        lines.append(line)
        remaining -= len(line) + separator_size

    if not lines:
        return MemoryPrompt()
    text = "<memory>\n" + "\n".join(lines) + "\n</memory>"
    return MemoryPrompt(text=text, count=len(lines), characters=len(text))


def create_memory_store(
    database_url: str,
    schema_path: Path,
) -> tuple[ConnectionPool, "MemoryStore"]:
    # Supabase 세션 풀 15개를 여러 인스턴스가 나눠 쓰므로 기억 저장소는 2개로 제한한다.
    pool = ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=2,
        kwargs={
            "autocommit": True,
            "connect_timeout": 5,
            "row_factory": dict_row,
        },
        open=False,
    )
    try:
        pool.open(wait=True)
        statements = schema_path.read_text(encoding="utf-8").split(";")
        with pool.connection() as connection:
            with connection.transaction():
                for statement in statements:
                    if statement.strip():
                        connection.execute(statement)
        return pool, MemoryStore(pool)
    except BaseException:
        pool.close()
        raise


def _delete_expired_project_context(connection, user_id: str, project_id: str) -> int:
    cursor = connection.execute(
        """DELETE FROM public.user_memories
           WHERE user_id = %s AND project_id = %s
             AND kind = 'project_context'
             AND updated_at <= now() - make_interval(days => %s)""",
        (user_id, project_id, PROJECT_CONTEXT_TTL_DAYS),
    )
    return cursor.rowcount


class MemoryStore:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    @contextmanager
    def _connection(self):
        try:
            with self.pool.connection() as connection:
                yield connection
        except (PsycopgError, PoolTimeout) as exc:
            raise MemoryStoreUnavailable("MEMORY_STORE_UNAVAILABLE") from exc

    def save(
        self,
        *,
        user_id: str,
        project_id: str,
        kind: str,
        key: str,
        value: str,
    ) -> dict[str, Any]:
        key = validate_memory_key(key)
        value = validate_memory_value(value)
        with self._connection() as connection:
            with connection.transaction():
                scope_lock = f"user_memories:{user_id}:{project_id}"
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (scope_lock,),
                )
                # 만료된 기억은 범위당 개수 한도에서 빼고, 같은 키로 다시 저장하면 새 기억으로 만든다.
                _delete_expired_project_context(connection, user_id, project_id)
                existing = connection.execute(
                    """SELECT 1 FROM public.user_memories
                       WHERE user_id = %s AND project_id = %s
                         AND kind = %s AND key = %s""",
                    (user_id, project_id, kind, key),
                ).fetchone()
                if existing is None:
                    count = connection.execute(
                        """SELECT count(*) AS count FROM public.user_memories
                           WHERE user_id = %s AND project_id = %s""",
                        (user_id, project_id),
                    ).fetchone()["count"]
                    if count >= MAX_MEMORIES_PER_SCOPE:
                        raise MemoryLimitExceeded("MEMORY_SCOPE_LIMIT")

                row = connection.execute(
                    """INSERT INTO public.user_memories
                           (user_id, project_id, kind, key, value)
                       VALUES (%s, %s, %s, %s, %s)
                       ON CONFLICT (user_id, project_id, kind, key)
                       DO UPDATE SET value = EXCLUDED.value, updated_at = now()
                       RETURNING kind, key, value, updated_at""",
                    (user_id, project_id, kind, key, value),
                ).fetchone()
        return dict(row)

    def list_for(
        self,
        *,
        user_id: str,
        project_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if project_id is None:
                rows = connection.execute(
                    """SELECT kind, key, value, updated_at
                       FROM public.user_memories
                       WHERE user_id = %s AND project_id = '*'
                         AND kind = 'answer_preference'
                       ORDER BY key""",
                    (user_id,),
                ).fetchall()
            else:
                # 조회 때마다 이 범위의 만료 기억을 지워 프롬프트·목록에 다시 나오지 않게 한다.
                _delete_expired_project_context(connection, user_id, project_id)
                rows = connection.execute(
                    """SELECT kind, key, value, updated_at
                       FROM public.user_memories
                       WHERE user_id = %s AND (
                           (project_id = %s AND kind = 'project_context')
                           OR (project_id = '*' AND kind = 'answer_preference')
                       )
                       ORDER BY CASE kind
                           WHEN 'project_context' THEN 0
                           ELSE 1
                       END, key""",
                    (user_id, project_id),
                ).fetchall()
        return [dict(row) for row in rows]

    def delete(
        self,
        *,
        user_id: str,
        project_id: str,
        kind: str,
        key: str,
    ) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                """DELETE FROM public.user_memories
                   WHERE user_id = %s AND project_id = %s
                     AND kind = %s AND key = %s
                   RETURNING 1""",
                (user_id, project_id, kind, key),
            ).fetchone()
        return row is not None

    def delete_project_memories(self, *, user_id: str, project_id: str) -> int:
        if project_id == "*":
            raise ValueError("PROJECT_SCOPE_REQUIRED")
        with self._connection() as connection:
            cursor = connection.execute(
                """DELETE FROM public.user_memories
                   WHERE user_id = %s AND project_id = %s
                     AND kind = 'project_context'""",
                (user_id, project_id),
            )
        return cursor.rowcount

    def delete_user_memories(self, *, user_id: str) -> int:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM public.user_memories WHERE user_id = %s",
                (user_id,),
            )
        return cursor.rowcount
