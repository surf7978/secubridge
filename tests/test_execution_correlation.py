"""외부 호출 없이 정상·오류 응답의 실행 ID 연결을 검증한다."""
import pytest
from fastapi.testclient import TestClient
import backend.main as main
from backend.auth import current_principal, AuthenticatedPrincipal


@pytest.mark.parametrize("fails", [False, True])
def test_execution_id_is_returned_and_matches_workflow_even_on_error(monkeypatch, fails):
    observed = {}
    def invoke(graph, command, **kwargs):
        observed["execution_id"] = kwargs["execution_id"]
        kwargs["context"]["trace_id"] = "a" * 32
        if fails:
            raise RuntimeError("synthetic failure")
        return {
            "status": "no_result",
            "deep_agent_status": "skipped",
            "deep_agent_attempts": 0,
            "deep_agent_skip_reason": "CODE_SNIPPET_MISSING",
        }
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(main, "_graph", lambda _: object())
    monkeypatch.setattr(main, "_invoke_workflow", invoke)
    main.app.dependency_overrides[current_principal] = lambda: AuthenticatedPrincipal(
        user_id="test-user", project_ids=frozenset({"test-project"}))
    try:
        response = TestClient(main.app).post("/v1/remediation/answer", json={
            "project_id": "test-project", "task": "fix_plan", "finding_text": "synthetic"})
        assert response.status_code == (502 if fails else 200)
        assert response.headers["X-Execution-ID"] == observed["execution_id"]
        assert response.headers["X-Trace-ID"] == "a" * 32
        if not fails:
            assert response.json()["execution_id"] == observed["execution_id"]
            assert response.json()["deep_agent_skip_reason"] == "CODE_SNIPPET_MISSING"
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.parametrize("code_snippet", [None, "  \n "])
def test_code_analysis_required_rejects_missing_or_blank_code_before_workflow(
    monkeypatch, code_snippet,
):
    monkeypatch.setattr(main, "_graph", lambda _request: pytest.fail("workflow must not start"))
    main.app.dependency_overrides[current_principal] = lambda: AuthenticatedPrincipal(
        user_id="test-user", project_ids=frozenset({"test-project"}))
    try:
        response = TestClient(main.app).post("/v1/remediation/answer", json={
            "project_id": "test-project",
            "task": "fix_plan",
            "finding_text": "synthetic finding",
            "code_snippet": code_snippet,
            "code_analysis_required": True,
        })
        assert response.status_code == 422
        assert response.json() == {"code": "CODE_SNIPPET_REQUIRED"}
    finally:
        main.app.dependency_overrides.clear()


def test_code_analysis_requirement_with_code_reaches_workflow(monkeypatch):
    observed = {}

    def invoke(graph, command, **kwargs):
        observed["code_snippet"] = command["code_snippet"]
        return {"status": "no_result"}

    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(main, "_graph", lambda _request: object())
    monkeypatch.setattr(main, "_invoke_workflow", invoke)
    main.app.dependency_overrides[current_principal] = lambda: AuthenticatedPrincipal(
        user_id="test-user", project_ids=frozenset({"test-project"}))
    try:
        response = TestClient(main.app).post("/v1/remediation/answer", json={
            "project_id": "test-project",
            "task": "fix_plan",
            "finding_text": "synthetic finding",
            "code_snippet": "String query = input;",
            "code_analysis_required": True,
        })
        assert response.status_code == 200
        assert observed["code_snippet"] == "String query = input;"
    finally:
        main.app.dependency_overrides.clear()
