"""업무 화면의 수정안 작성만 업무 분류를 건너뛰도록 서버 문맥에 표시하는지 검사한다. 외부 호출 없음."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.auth import AuthenticatedPrincipal, current_principal
from backend.contracts import RemediationRequest
from backend.workflow import graph_bridge

RESULT = {"status": "no_result", "deep_agent_status": "skipped", "deep_agent_attempts": 0}


def capture(monkeypatch):
    seen = {}
    def invoke(graph, command, **kwargs):
        seen["context"] = dict(kwargs["context"])
        return RESULT
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(main, "_graph", lambda _request: object())
    monkeypatch.setattr(main, "_invoke_workflow", invoke)
    return seen


def test_public_answer_api_never_locks_task(monkeypatch):
    seen = capture(monkeypatch)
    main.app.dependency_overrides[current_principal] = lambda: AuthenticatedPrincipal(
        user_id="test-user", project_ids=frozenset({"test-project"}))
    try:
        response = TestClient(main.app).post("/v1/remediation/answer", json={
            "project_id": "test-project", "task": "fix_plan", "finding_text": "synthetic"})
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 200
    assert "task_locked" not in seen["context"]


def test_server_marked_request_locks_task(monkeypatch):
    seen = capture(monkeypatch)
    request = SimpleNamespace(
        state=SimpleNamespace(workflow_task_locked=True, execution_id="e" * 32),
        app=SimpleNamespace(state=SimpleNamespace(memory_store=None)))
    principal = AuthenticatedPrincipal(user_id="test-user", project_ids=frozenset({"test-project"}))
    main.start_remediation(RemediationRequest(project_id="test-project", task="fix_plan",
                                              finding_text="synthetic"), request, principal)
    assert seen["context"]["task_locked"] is True


def test_workflow_generate_marks_request_before_starting_graph(monkeypatch):
    marked = {}
    def start(payload, request, principal):
        marked["locked"] = getattr(request.state, "workflow_task_locked", None)
        marked["task"] = payload.task
        return "started"
    monkeypatch.setattr(main, "start_remediation", start)
    monkeypatch.setattr(graph_bridge, "_input", lambda state, project_id: SimpleNamespace(task="fix_plan"))
    request = SimpleNamespace(state=SimpleNamespace())
    assert graph_bridge._call(request, "generate", "user", "project", "e" * 32, {}, {}) == "started"
    assert marked == {"locked": True, "task": "fix_plan"}
