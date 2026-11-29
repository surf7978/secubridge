"""같은 실행에 승인과 반려가 동시에 들어와도 결정 하나만 확정되는지 확인한다."""
from contextlib import contextmanager
from threading import Barrier, Lock, Thread
from time import sleep
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.auth import AuthenticatedPrincipal, current_principal

EXECUTION_ID = "a" * 32


class FakeGraph:
    """interrupt 대기 중인 실행 하나. resume이 끝나기 전까지 상태는 pending이다."""

    def __init__(self):
        self.status = "pending_approval"
        self.resumes = []

    def get_state(self, config):
        return SimpleNamespace(
            values={"scope": {"user_id": "u1", "project_id": "p1"},
                    "draft": {"draft_id": "d1"}, "status": self.status},
            tasks=[SimpleNamespace(interrupts=[1])] if self.status == "pending_approval" else [],
        )


@contextmanager
def _thread_lock_factory(held, key):
    guard = held.setdefault(key, Lock())
    acquired = guard.acquire(blocking=False)
    try:
        yield acquired
    finally:
        if acquired:
            guard.release()


@pytest.fixture
def client(monkeypatch):
    graph = FakeGraph()

    def invoke(_graph, command, **_kwargs):
        sleep(0.2)  # 상태 확인과 기록 사이의 틈을 넓혀 경쟁을 드러낸다.
        graph.resumes.append(command.resume["approved"])
        graph.status = "approved" if command.resume["approved"] else "rejected"
        return {"status": graph.status}

    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(main, "_invoke_workflow", invoke)
    monkeypatch.setattr(main, "_runtime_context", lambda **_: {
        "workflow_run_usage": SimpleNamespace(snapshot=lambda: {"attempts": 0})})
    monkeypatch.setattr(main, "_response", lambda state, **_: {
        "status": state["status"], "execution_id": EXECUTION_ID, "mode": "live"})
    main.app.state.graph = graph
    main.app.dependency_overrides[current_principal] = lambda: AuthenticatedPrincipal(
        user_id="r1", project_ids=frozenset({"p1"}), roles=frozenset({"project_reviewer"}))
    yield TestClient(main.app), graph
    main.app.dependency_overrides.clear()


def _post_both(test_client):
    barrier = Barrier(2)
    codes = {}

    def call(name, approved):
        barrier.wait()
        response = test_client.post(
            f"/v1/remediation/answer/{EXECUTION_ID}/approval",
            json={"project_id": "p1", "draft_id": "d1", "approved": approved},
        )
        codes[name] = response.status_code, response.json()

    threads = [Thread(target=call, args=("approve", True)), Thread(target=call, args=("reject", False))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return codes


def test_without_lock_both_decisions_resume_the_graph(client):
    """수정 전 동작의 재현: 잠금이 없으면 두 결정이 모두 그래프를 재개한다."""
    test_client, graph = client
    main.app.state.execution_lock = lambda key: main._no_lock()
    _post_both(test_client)
    assert sorted(graph.resumes) == [False, True]


def test_lock_lets_only_one_decision_resume_the_graph(client):
    test_client, graph = client
    held = {}
    main.app.state.execution_lock = lambda key: _thread_lock_factory(held, key)
    codes = _post_both(test_client)
    assert len(graph.resumes) == 1
    statuses = sorted(code for code, _ in codes.values())
    assert statuses == [200, 409]
    loser = next(body for code, body in codes.values() if code == 409)
    assert loser == {"code": "APPROVAL_IN_PROGRESS"}


def test_decision_after_completion_is_idempotent_or_conflicts(client):
    test_client, graph = client
    held = {}
    main.app.state.execution_lock = lambda key: _thread_lock_factory(held, key)
    url = f"/v1/remediation/answer/{EXECUTION_ID}/approval"
    body = {"project_id": "p1", "draft_id": "d1", "approved": True}
    assert test_client.post(url, json=body).status_code == 200
    assert test_client.post(url, json=body).status_code == 200
    conflict = test_client.post(url, json={**body, "approved": False})
    assert (conflict.status_code, conflict.json()["code"]) == (409, "DECISION_ALREADY_RECORDED")
    assert graph.resumes == [True]
