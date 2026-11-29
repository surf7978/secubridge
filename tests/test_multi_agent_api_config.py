from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import main
from backend.auth import AuthenticatedPrincipal, current_principal
from backend.contracts import ComponentNotConfigured, RemediationRequest
from backend.memory import MemoryPrompt


def _configure_fake_live_app(monkeypatch, graph):
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(main, "create_workflow_runtime", lambda: (None, graph))
    monkeypatch.setattr(main, "_memory_prompt_for_request", lambda *_args: MemoryPrompt())
    principal = AuthenticatedPrincipal(
        user_id="g4-api-test",
        project_ids=frozenset({"g4-api-project"}),
    )
    monkeypatch.setitem(main.app.dependency_overrides, current_principal, lambda: principal)


class _FakeGraph:
    def __init__(self):
        self.contexts = []

    def invoke(self, _command, *, config, context):
        self.contexts.append(context)
        return {
            "status": "no_result",
            "failure_reason": "SYNTHETIC_RESULT",
            "retrieval_hits": [],
            "routing_decision": {
                "task": "fix_plan",
                "reason": "요청된 조치안 검토를 위해 수정안 태스크를 선택했습니다.",
            },
            "multi_agent_status": "success",
            "multi_agent_memo": {"private": "do not return"},
        }


def _request(**updates):
    return {
        "project_id": "g4-api-project",
        "task": "fix_plan",
        "finding_text": "Synthetic SQL injection finding",
    } | updates


def test_multi_agent_flag_defaults_off_and_parses_server_values(monkeypatch):
    monkeypatch.delenv("MULTI_AGENT_ENABLED", raising=False)
    assert main._multi_agent_enabled() is False
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "YES")
    assert main._multi_agent_enabled() is True
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "off")
    assert main._multi_agent_enabled() is False
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "sometimes")
    with pytest.raises(ComponentNotConfigured, match="MULTI_AGENT_ENABLED"):
        main._multi_agent_enabled()


def test_runtime_rejects_simultaneous_live_orchestration_modes(monkeypatch):
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "1")
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "true")

    with pytest.raises(ComponentNotConfigured, match="ORCHESTRATION_MODE"):
        main._runtime_context()


def test_scaffold_reports_multi_agent_configuration_and_mode_conflict(monkeypatch):
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "0")
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "1")
    assert main.scaffold_status()["adapters"]["multi_agent"] == "enabled"

    monkeypatch.setenv("DEEP_AGENT_ENABLED", "1")
    assert main.scaffold_status()["adapters"]["deep_agent"] == "INVALID_CONFIG"
    assert main.scaffold_status()["adapters"]["multi_agent"] == "INVALID_CONFIG"


def test_api_selects_server_config_and_rejects_client_route_override(monkeypatch):
    graph = _FakeGraph()
    _configure_fake_live_app(monkeypatch, graph)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "0")
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "1")

    with TestClient(main.app) as client:
        response = client.post("/v1/remediation/answer", json=_request())
        override = client.post(
            "/v1/remediation/answer",
            json=_request(multi_agent_enabled=False),
        )

    assert response.status_code == 200
    assert response.json()["multi_agent_status"] == "success"
    assert response.json()["routing_decision"] == {
        "task": "fix_plan",
        "reason": "요청된 조치안 검토를 위해 수정안 태스크를 선택했습니다.",
    }
    assert response.json()["multi_agent_error_type"] is None
    assert "multi_agent_memo" not in response.json()
    assert graph.contexts[0]["multi_agent_enabled"] is True
    assert graph.contexts[0]["orchestration_mode"] == "g4_multi_agent"
    assert override.status_code == 422
    assert len(graph.contexts) == 1


def test_api_returns_service_error_for_conflicting_server_modes(monkeypatch):
    graph = _FakeGraph()
    _configure_fake_live_app(monkeypatch, graph)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "true")
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "true")

    with TestClient(main.app) as client:
        response = client.post("/v1/remediation/answer", json=_request())

    assert response.status_code == 503
    assert response.json() == {"code": "COMPONENT_NOT_CONFIGURED"}
    assert graph.contexts == []


def test_workflow_root_forwards_multi_agent_failure_summary(monkeypatch):
    captured = {}

    class Span:
        trace_id = "synthetic-trace"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def trace_metadata(self, **_kwargs):
            return True

        def metrics(self, **_kwargs):
            return True

        def workflow_result(self, **kwargs):
            captured.update(kwargs)
            return True

    class Graph:
        def invoke(self, _command, *, config, context):
            return {
                "status": "no_result",
                "failure_reason": "G4_SUBAGENT_BUDGET_EXCEEDED",
                "multi_agent_status": "budget_exceeded",
                "multi_agent_attempts": 1,
                "multi_agent_error_type": "G4_SUBAGENT_BUDGET_EXCEEDED",
            }

    monkeypatch.setattr(main, "observe", lambda *_args, **_kwargs: Span())
    monkeypatch.setattr(main, "flush_observations", lambda **_kwargs: True)
    trace_identity = {}

    @contextmanager
    def capture_identity(**values):
        trace_identity.update(values)
        yield

    monkeypatch.setattr(main, "trace_attributes", capture_identity)

    result = main._invoke_workflow(
        Graph(), {}, config={}, context={"orchestration_mode": "g4_multi_agent"},
        execution_id="synthetic-execution", user_id="synthetic-user", route="answer",
    )

    assert result["status"] == "no_result"
    assert trace_identity == {
        "user_id": "synthetic-user",
        "session_id": "synthetic-execution",
    }
    assert captured["failure_code"] == "G4_SUBAGENT_BUDGET_EXCEEDED"
    assert captured["multi_agent_status"] == "budget_exceeded"
    assert captured["multi_agent_attempts"] == 1
    assert captured["multi_agent_error_type"] == "G4_SUBAGENT_BUDGET_EXCEEDED"


def test_request_contract_does_not_expose_the_server_only_flag():
    with pytest.raises(ValidationError):
        RemediationRequest.model_validate(_request(multi_agent_enabled=True))


@pytest.mark.parametrize("bad_error", [
    "PRIVATE_EXCEPTION <script>alert(1)</script>",
    {"message": "PRIVATE_EXCEPTION"},
    7,
])
def test_response_drops_unrecognized_g4_error_values(bad_error):
    response = main._response(
        {
            "status": "no_result",
            "multi_agent_status": "failed",
            "multi_agent_error_type": bad_error,
            "multi_agent_memo": {"private": "DO_NOT_RETURN"},
        },
        execution_id="synthetic-execution",
        mode="live",
    )

    assert response.multi_agent_error_type is None
    assert "DO_NOT_RETURN" not in response.model_dump_json()


def test_response_exposes_only_valid_decision_and_allowlisted_g4_error():
    response = main._response(
        {
            "status": "no_result",
            "routing_decision": {
                "task": None,
                "reason": "요청 조건과 맞는 지원 태스크가 없어 보류했습니다.",
            },
            "multi_agent_status": "budget_exceeded",
            "multi_agent_error_type": "G4_SUBAGENT_BUDGET_EXCEEDED",
        },
        execution_id="synthetic-execution",
        mode="live",
    )

    assert response.routing_decision is not None
    assert response.routing_decision.task is None
    assert response.multi_agent_error_type == "G4_SUBAGENT_BUDGET_EXCEEDED"


def test_response_omits_invalid_decisions_and_all_demo_diagnostics():
    state = {
        "status": "no_result",
        "routing_decision": {"task": "admin", "reason": "invalid"},
        "multi_agent_status": "failed",
        "multi_agent_error_type": "G4_SUBAGENT_INVOCATION_FAILED",
    }
    live = main._response(state, execution_id="live-id", mode="live")
    demo = main._response(state, execution_id="demo-id", mode="demo")

    assert live.routing_decision is None
    assert demo.routing_decision is None
    assert demo.multi_agent_error_type is None
