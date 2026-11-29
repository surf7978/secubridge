"""Prove that an approval can resume through FastAPI after a process restart."""
from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest


def _validate_test_database() -> None:
    value = os.getenv("G4_TEST_DATABASE_URL", "").strip()
    if not value:
        pytest.skip("Set G4_TEST_DATABASE_URL to a disposable g4_test_* PostgreSQL database")
    parsed = urlsplit(value)
    database = unquote(parsed.path.lstrip("/"))
    if parsed.scheme not in {"postgres", "postgresql"} or not database.startswith("g4_test_"):
        pytest.fail("G4_TEST_DATABASE_URL must point to a dedicated g4_test_* database")


def _run_worker(
    phase: str,
    project_id: str,
    previous: dict | None = None,
) -> dict:
    __tracebackhide__ = True
    environment = {
        **os.environ,
        "G4_TEST_PROJECT_ID": project_id,
        "DEMO_MODE": "0",
        "DEEP_AGENT_ENABLED": "false",
        "LANGFUSE_ENABLED": "0",
        "OPENROUTER_CHAT_MODEL": "g4-test-no-call",
        "OPENROUTER_API_KEY": "g4-test-no-call",
    }
    if previous is not None:
        environment.update({
            "G4_TEST_EXECUTION_ID": previous["execution_id"],
            "G4_TEST_DRAFT_ID": previous["draft_id"],
            "G4_TEST_INITIATOR_ID": previous["initiator_id"],
        })
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--worker", phase],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, (
        f"{phase} worker failed (exit {result.returncode})\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, f"{phase} worker returned no result; stderr:\n{result.stderr}"
    return json.loads(lines[-1])


def test_approval_resumes_from_postgres_after_a_real_process_restart():
    _validate_test_database()
    project_id = "g4-test-" + uuid4().hex

    before_restart = _run_worker("start", project_id)
    assert before_restart["http_status"] == 200
    assert before_restart["status"] == "pending_approval"
    assert before_restart["checkpoint_has_interrupt"] is True
    assert before_restart["checkpoint_draft_id"] == before_restart["draft_id"]
    assert before_restart["adapter_calls"] == {
        "retrieve": 1,
        "grade": 1,
        "draft": 1,
        "verify": 1,
    }

    after_restart = _run_worker("approve", project_id, before_restart)
    assert before_restart["pid"] != after_restart["pid"]
    assert after_restart["checkpoint_had_interrupt"] is True
    assert after_restart["checkpoint_draft_id"] == before_restart["draft_id"]
    assert after_restart["checkpoint_initiator_id"] == before_restart["initiator_id"]
    assert after_restart["retrieval_hash_before"] == before_restart["retrieval_hash"]
    assert after_restart["http_status"] == 200
    assert after_restart["status"] == "approved"
    assert after_restart["final_checkpoint_status"] == "approved"
    assert after_restart["retrieval_hash_after"] == before_restart["retrieval_hash"]
    assert after_restart["adapter_calls"] == {
        "retrieve": 0,
        "grade": 0,
        "draft": 0,
        "verify": 0,
    }
    assert after_restart["repeat_http_status"] == 200
    assert after_restart["repeat_status"] == "approved"
    assert after_restart["opposite_http_status"] == 409
    assert after_restart["opposite_error"] == "DECISION_ALREADY_RECORDED"
    assert after_restart["approval_rows"] == 1
    assert after_restart["approval_user_id"] == before_restart["initiator_id"]
    assert after_restart["approval_reviewer_id"] == "g4-test-reviewer"
    assert after_restart["approval_project_id"] == project_id


def _worker(phase: str) -> dict:
    """Run one app process with the real PostgreSQL runtime and stubbed LLM adapters."""
    os.environ["DATABASE_URL"] = os.environ["G4_TEST_DATABASE_URL"]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    from fastapi.testclient import TestClient

    from backend import main
    from backend.auth import AuthenticatedPrincipal, current_principal
    from backend.contracts import Chunk, Claim, Draft, RetrievalHit, Scope
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.services import workflow_runtime

    calls = {"retrieve": 0, "grade": 0, "draft": 0, "verify": 0}
    project_id = os.environ["G4_TEST_PROJECT_ID"]
    source_text = "검증용 공식 근거 문장입니다."
    hit = RetrievalHit(
        chunk=Chunk(
            chunk_id="g4-test-chunk",
            doc_id="g4-test-doc",
            source_sha256="a" * 64,
            text=source_text,
            start=0,
            end=len(source_text),
            text_sha256=sha256(source_text.encode()).hexdigest(),
        ),
        rank=1,
        score=1.0,
        retrieval_method="g4_test_fixture",
    )

    def retriever(_query, *, k):
        calls["retrieve"] += 1
        assert k >= 1
        return [hit]

    def evidence_grader(**_kwargs):
        calls["grade"] += 1
        return {"sufficient": True, "reason": "G4_TEST_FIXTURE"}

    def query_rewriter(*, current_query, **_kwargs):
        return current_query

    def draft_agent(_state, **_kwargs):
        calls["draft"] += 1
        return Draft(
            draft_id=uuid4().hex,
            claims=[Claim(text="검증용 조치 초안입니다.", citation_ids=["g4-test-chunk"])],
        )

    def verifier(**_kwargs):
        calls["verify"] += 1
        return {"valid": True, "reason": "G4_TEST_FIXTURE"}

    def test_adapters():
        return {
            "retriever": retriever,
            "task_router": lambda *, requested_task, **_kwargs: {
                "task": requested_task,
                "reason": "G4_TEST_FIXTURE",
            },
            "evidence_grader": evidence_grader,
            "query_rewriter": query_rewriter,
            "standard_mapping_agent": draft_agent,
            "fix_plan_agent": draft_agent,
            "recheck_agent": draft_agent,
            "verifier": verifier,
        }

    # Keep the production PostgreSQL runtime, graph, checkpointer, advisory lock,
    # API routes, and approval recorder. Only replace provider-backed adapters.
    workflow_runtime.create_workflow_adapters = test_adapters
    main.DEMO_MODE = False

    if phase == "start":
        initiator_id = "g4-test-initiator"
        principal = AuthenticatedPrincipal(
            user_id=initiator_id,
            project_ids=frozenset({project_id}),
            roles=frozenset(),
        )
        main.app.dependency_overrides[current_principal] = lambda: principal
        try:
            with TestClient(main.app) as client:
                assert main.app.state.graph is not None, (
                    "workflow startup failed: "
                    f"{main.app.state.workflow_error or 'unknown'}"
                )
                response = client.post("/v1/remediation/answer", json={
                    "project_id": project_id,
                    "task": "map_standard",
                    "finding_text": "G4 승인 재개 통합 검증용 합성 질의입니다.",
                })
                assert response.status_code == 200, response.text
                body = response.json()
                config = project_checkpoint_config(Scope(
                    user_id=initiator_id, project_id=project_id,
                ), body["execution_id"])
                snapshot = main.app.state.graph.get_state(config)
                return {
                    "pid": os.getpid(),
                    "initiator_id": initiator_id,
                    "http_status": response.status_code,
                    "status": body["status"],
                    "execution_id": body["execution_id"],
                    "draft_id": body["draft_id"],
                    "retrieval_hash": body["retrieval_hash"],
                    "checkpoint_has_interrupt": any(
                        getattr(task, "interrupts", ()) for task in (snapshot.tasks or ())
                    ),
                    "checkpoint_draft_id": snapshot.values["draft"]["draft_id"],
                    "adapter_calls": dict(calls),
                }
        finally:
            main.app.dependency_overrides.clear()

    if phase != "approve":
        raise ValueError("WORKER_PHASE_INVALID")

    execution_id = os.environ["G4_TEST_EXECUTION_ID"]
    draft_id = os.environ["G4_TEST_DRAFT_ID"]
    initiator_id = os.environ["G4_TEST_INITIATOR_ID"]
    reviewer_id = "g4-test-reviewer"
    principal = AuthenticatedPrincipal(
        user_id=reviewer_id,
        project_ids=frozenset({project_id}),
        roles=frozenset({"project_reviewer"}),
    )
    main.app.dependency_overrides[current_principal] = lambda: principal
    try:
        with TestClient(main.app) as client:
            config = project_checkpoint_config(Scope(
                user_id=reviewer_id, project_id=project_id,
            ), execution_id)
            before = main.app.state.graph.get_state(config)
            response = client.post(
                f"/v1/remediation/answer/{execution_id}/approval",
                json={"project_id": project_id, "draft_id": draft_id, "approved": True},
            )
            body = response.json()
            after = main.app.state.graph.get_state(config)
            repeat = client.post(
                f"/v1/remediation/answer/{execution_id}/approval",
                json={"project_id": project_id, "draft_id": draft_id, "approved": True},
            )
            opposite = client.post(
                f"/v1/remediation/answer/{execution_id}/approval",
                json={"project_id": project_id, "draft_id": draft_id, "approved": False},
            )
            with main.app.state.database_pool.connection() as connection:
                approval = connection.execute(
                    """SELECT count(*) AS rows,
                              min(user_id) AS user_id,
                              min(reviewer_id) AS reviewer_id,
                              min(project_id) AS project_id
                       FROM remediation_approval_history WHERE draft_id = %s""",
                    (draft_id,),
                ).fetchone()
            return {
                "pid": os.getpid(),
                "checkpoint_had_interrupt": any(
                    getattr(task, "interrupts", ()) for task in (before.tasks or ())
                ),
                "checkpoint_draft_id": before.values["draft"]["draft_id"],
                "checkpoint_initiator_id": before.values["scope"]["user_id"],
                "retrieval_hash_before": before.values["retrieval_hash"],
                "http_status": response.status_code,
                "status": body.get("status"),
                "final_checkpoint_status": after.values.get("status"),
                "retrieval_hash_after": after.values.get("retrieval_hash"),
                "adapter_calls": dict(calls),
                "repeat_http_status": repeat.status_code,
                "repeat_status": repeat.json().get("status"),
                "opposite_http_status": opposite.status_code,
                "opposite_error": opposite.json().get("code"),
                "approval_rows": approval["rows"],
                "approval_user_id": approval["user_id"],
                "approval_reviewer_id": approval["reviewer_id"],
                "approval_project_id": approval["project_id"],
            }
    finally:
        main.app.dependency_overrides.clear()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit("Usage: test_postgres_approval_resume.py --worker <start|approve>")
    print(json.dumps(_worker(sys.argv[2]), ensure_ascii=False))
