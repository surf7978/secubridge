"""Run an internal smoke check of the personal database from Modal."""

import os
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import modal


ROOT = Path(__file__).resolve().parents[1]
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements(str(ROOT / "backend/requirements.txt"))
    .env({
        "PYTHONPATH": "/app",
        "DEMO_MODE": "1",
        "LANGFUSE_ENABLED": "0",
        "DEEP_AGENT_ENABLED": "0",
        "MULTI_AGENT_ENABLED": "0",
        "WORKFLOW_GRAPH_SCHEMA": "secubridge_graph",
    })
    .workdir("/app")
    .add_local_dir(ROOT / "backend", "/app/backend", ignore=["**/__pycache__", "**/.env*", "**/*.pyc"])
    .add_local_file(ROOT / "scripts/modal_secubridge_db.py", "/app/scripts/modal_secubridge_db.py")
)
app = modal.App("secubridge-db-check")


class Review(TypedDict, total=False):
    approved: bool


def review_graph(pool):
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def review(state: Review):
        return {"approved": interrupt("합성 조치안 승인 확인") is True}

    builder = StateGraph(Review)
    builder.add_node("review", review)
    builder.add_edge(START, "review")
    builder.add_edge("review", END)
    return builder.compile(checkpointer=PostgresSaver(pool))


@app.function(
    image=image, cpu=1, memory=1024, timeout=150, min_containers=0, max_containers=1,
    secrets=[modal.Secret.from_name("secubridge-postgres")], include_source=False,
)
def check_database() -> dict[str, bool]:
    import psycopg
    from backend.services.personal_database import personal_database_url

    try:
        database_url = personal_database_url()
    except Exception:
        raise RuntimeError("DATABASE_PASSWORD_NOT_CONFIGURED") from None
    try:
        with psycopg.connect(database_url) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error as exc:
        message = str(exc).lower()
        if exc.sqlstate == "28P01" or "password authentication failed" in message:
            raise RuntimeError("PERSONAL_DATABASE_PASSWORD_REJECTED") from None
        raise RuntimeError("PERSONAL_DATABASE_CONNECT_FAILED") from None
    try:
        return verify_workflow_persistence(database_url)
    except Exception as exc:
        # No connection details are forwarded into Modal's run history.
        error_type = type(exc).__name__
        raise RuntimeError(f"PERSONAL_DATABASE_SMOKE_FAILED ({error_type})") from None


def verify_workflow_persistence(database_url) -> dict[str, bool]:
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.types import Command
    from backend.services.workflow_runtime import create_workflow_runtime
    from backend.workflow.models import ProjectCreate
    from backend.workflow.postgres_store import PostgresStore
    from backend.workflow.store import WorkflowError

    os.environ["DATABASE_URL"] = database_url
    owner = f"modal-check-{uuid4().hex}"
    store = PostgresStore(database_url)
    project_id = None
    thread = {"configurable": {"thread_id": owner}}
    first_pool = second_pool = None
    try:
        project = store.create(owner, ProjectCreate(name="개인 저장소 연결 확인", approval_policy="OWNER_ONLY"))
        project_id = project["id"]
        assert PostgresStore(database_url).read(project_id, owner)["version"] == 1
        try:
            store.read(project_id, f"{owner}-other")
        except WorkflowError as exc:
            assert exc.code == "PROJECT_ACCESS_DENIED"
        else:
            raise AssertionError("OTHER_USER_COULD_READ")

        first_pool, _ = create_workflow_runtime(allow_demo=True)
        paused = review_graph(first_pool).invoke({}, thread)
        assert paused.get("__interrupt__")
        first_pool.close()
        first_pool = None

        second_pool, _ = create_workflow_runtime(allow_demo=True)
        graph = review_graph(second_pool)
        assert any(task.interrupts for task in graph.get_state(thread).tasks)
        assert graph.invoke(Command(resume=True), thread)["approved"] is True
        assert graph.get_state(thread).values["approved"] is True
        return {"project_persists": True, "owner_isolation": True, "approval_resumes": True}
    finally:
        try:
            pool = second_pool or first_pool
            if pool is not None:
                PostgresSaver(pool).delete_thread(owner)
        finally:
            for pool in (first_pool, second_pool):
                if pool is not None:
                    pool.close()
            if project_id:
                with store.connection(True) as db:
                    db.execute("DELETE FROM wf_versions WHERE project_id = ? AND actor_id = ?", (project_id, owner))
                    db.execute("DELETE FROM wf_projects WHERE id = ? AND owner_id = ?", (project_id, owner))


@app.local_entrypoint()
def smoke():
    print(check_database.remote())

