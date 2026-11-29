"""Lifecycle-managed PostgreSQL checkpointer and approval recorder."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from backend.contracts import ApprovalDecision, ComponentNotConfigured, Draft, Scope
from backend.graph.build import build_graph
from backend.graph.llm_adapters import create_workflow_adapters
from backend.services.llm import generation_config_error


def _approval_recorder(pool: ConnectionPool):
    def record(scope: Scope, draft: Draft, decision: ApprovalDecision) -> None:
        if (decision.approved is not True or decision.draft_id != draft.draft_id
                or not decision.reviewer_id):
            raise ValueError("APPROVAL_DECISION_INVALID")
        serialized_draft = json.dumps(draft.model_dump(mode="json"), ensure_ascii=False)
        with pool.connection() as connection:
            row = connection.execute(
                """INSERT INTO public.remediation_approval_history
                   (draft_id, user_id, reviewer_id, project_id, approved, draft)
                   VALUES (%s, %s, %s, %s, TRUE, %s::jsonb)
                   ON CONFLICT (draft_id) DO UPDATE SET draft_id = EXCLUDED.draft_id
                   WHERE remediation_approval_history.user_id = EXCLUDED.user_id
                     AND remediation_approval_history.reviewer_id = EXCLUDED.reviewer_id
                     AND remediation_approval_history.project_id = EXCLUDED.project_id
                     AND remediation_approval_history.approved = EXCLUDED.approved
                   RETURNING draft_id""",
                (draft.draft_id, scope.user_id, decision.reviewer_id,
                 scope.project_id, serialized_draft),
            ).fetchone()
        if row is None:
            raise ValueError("APPROVAL_IDEMPOTENCY_CONFLICT")
    return record


@contextmanager
def execution_lock(pool: ConnectionPool, key: str):
    """같은 key를 처리 중인 요청이 있으면 기다리지 않고 False를 돌려준다.

    Postgres advisory lock이라 Cloud Run 인스턴스가 여러 개여도 막는다. 풀 연결을 오래 잡아
    체크포인터가 쓸 연결이 모자라지 않도록 풀 밖의 별도 연결로 잠근다.
    """
    with psycopg.connect(pool.conninfo, autocommit=True) as connection:
        acquired = connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked", (key,)
        ).fetchone()[0]
        try:
            yield bool(acquired)
        finally:
            if acquired:
                connection.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def create_workflow_runtime(*, allow_demo: bool = False):
    """Create resources owned by FastAPI lifespan; caller must close the pool."""
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise ComponentNotConfigured("DATABASE")
    if not allow_demo:
        missing_model_config = generation_config_error()
        if missing_model_config:
            raise ComponentNotConfigured(missing_model_config)

    # Checkpoints contain only plain JSON-like State values in this workflow.
    # Strict msgpack disables unsafe pickle fallbacks during restore.
    os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
    from langgraph.checkpoint.postgres import PostgresSaver

    graph_schema = os.getenv("WORKFLOW_GRAPH_SCHEMA", "").strip()

    def configure(connection):
        connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(graph_schema)))

    # Supabase 세션 풀은 계정·DB당 15개다. 상시 인스턴스 여러 개가 나눠 쓰므로 인스턴스당 상한을 작게 둔다.
    pool = ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=4,
        kwargs={
            "autocommit": True,
            "connect_timeout": 5,
            "row_factory": dict_row,
        },
        configure=configure if graph_schema else None,
        open=False,
    )
    try:
        pool.open(wait=True)
        with pool.connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS public.remediation_approval_history (
                    draft_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    approved BOOLEAN NOT NULL CHECK (approved IS TRUE),
                    draft JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )"""
            )
            connection.execute(
                "ALTER TABLE public.remediation_approval_history "
                "ADD COLUMN IF NOT EXISTS reviewer_id TEXT"
            )
        checkpointer = PostgresSaver(pool)
        checkpointer.setup()
        graph = build_graph(
            checkpointer=checkpointer,
            approval_recorder=_approval_recorder(pool),
            **create_workflow_adapters(),
        )
        return pool, graph
    except BaseException:
        pool.close()
        raise
