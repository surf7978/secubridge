"""화면(비밀번호 세션) 경로 /api/workflow/memories와 화면 초안 생성의 기억 주입 확인.

DB 없이 MemoryStore와 같은 범위 규칙을 따르는 메모리 대역으로 확인한다.
실제 PostgreSQL 격리는 tests/test_memory_isolation.py가 맡는다.
"""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.memory import InvalidMemoryValue, MemoryLimitExceeded, MemoryStoreUnavailable
from backend.workflow.api import install

PROJECT_A = "project-a"


class FakeMemoryStore:
    """backend.memory.MemoryStore의 범위 규칙(user_id 우선, '*'는 계정 범위)만 흉내 낸다."""

    def __init__(self):
        self.rows = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise MemoryStoreUnavailable("MEMORY_STORE_UNAVAILABLE")

    def save(self, *, user_id, project_id, kind, key, value):
        self._check()
        if "sk-" in value:
            raise InvalidMemoryValue("MEMORY_VALUE_SENSITIVE")
        if len([k for k in self.rows if k[:2] == (user_id, project_id)]) >= 20:
            raise MemoryLimitExceeded("MEMORY_SCOPE_LIMIT")
        row = {"kind": kind, "key": key, "value": value, "updated_at": datetime.now(timezone.utc)}
        self.rows[(user_id, project_id, kind, key)] = row
        return row

    def list_for(self, *, user_id, project_id):
        self._check()
        result = []
        for (uid, pid, kind, _key), row in self.rows.items():
            if uid != user_id:
                continue
            if pid == "*" and kind == "answer_preference":
                result.append(row)
            elif project_id is not None and pid == project_id and kind == "project_context":
                result.append(row)
        return sorted(result, key=lambda r: r["kind"] != "project_context")

    def delete(self, *, user_id, project_id, kind, key):
        self._check()
        return self.rows.pop((user_id, project_id, kind, key), None) is not None


@pytest.fixture
def memory_store():
    return FakeMemoryStore()


@pytest.fixture
def client(memory_store):
    app = FastAPI()
    install(app)
    app.state.workflow_identity_provider = lambda request: request.headers.get("x-test-actor")
    app.state.memory_store = memory_store
    with TestClient(app) as test_client:
        yield test_client


def as_user(user):
    return {"x-test-actor": user}


def save(client, user, body):
    return client.post("/api/workflow/memories", json=body, headers=as_user(user))


def test_requires_session(client):
    assert client.get("/api/workflow/memories").status_code == 401


def test_save_list_and_delete_own_memories(client):
    assert save(client, "user-a", {"kind": "answer_preference", "key": "format",
                                   "value": "표"}).status_code == 200
    listed = client.get("/api/workflow/memories", headers=as_user("user-a")).json()
    assert [(i["kind"], i["key"], i["value"]) for i in listed["items"]] == [("answer_preference", "format", "표")]

    deleted = client.delete("/api/workflow/memories/answer_preference/format", headers=as_user("user-a"))
    assert deleted.status_code == 204
    again = client.delete("/api/workflow/memories/answer_preference/format", headers=as_user("user-a"))
    assert again.status_code == 404 and again.json() == {"code": "MEMORY_NOT_FOUND"}


def test_users_never_see_or_delete_each_others_memories(client, memory_store):
    save(client, "user-a", {"kind": "answer_preference", "key": "format", "value": "A_PRIVATE"})
    save(client, "user-b", {"kind": "answer_preference", "key": "format", "value": "B_PRIVATE"})

    b_items = client.get("/api/workflow/memories", headers=as_user("user-b")).json()["items"]
    assert [i["value"] for i in b_items] == ["B_PRIVATE"]

    # B가 같은 키를 지워도 B 자신의 행만 지워지고 A의 기억은 남는다.
    assert client.delete("/api/workflow/memories/answer_preference/format",
                         headers=as_user("user-b")).status_code == 204
    a_items = client.get("/api/workflow/memories", headers=as_user("user-a")).json()["items"]
    assert [i["value"] for i in a_items] == ["A_PRIVATE"]


def test_project_context_is_not_managed_on_screen_path(client, memory_store):
    """업무 프로젝트의 사실은 환경 정보가 원본이라 화면 경로는 project_context를 받지 않는다."""
    rejected = save(client, "user-a", {"kind": "project_context", "key": "language",
                                       "value": "Java", "project_id": PROJECT_A})
    assert rejected.status_code == 422 and rejected.json() == {"code": "PROJECT_CONTEXT_USES_ENVIRONMENT"}
    assert memory_store.rows == {}

    # 다른 경로(/v1)로 저장된 project_context가 있어도 화면 목록·삭제 대상이 아니다.
    memory_store.save(user_id="user-a", project_id=PROJECT_A, kind="project_context",
                      key="language", value="Java")
    listed = client.get(f"/api/workflow/memories?project_id={PROJECT_A}", headers=as_user("user-a")).json()
    assert listed == {"items": []}
    blocked = client.delete(f"/api/workflow/memories/project_context/language?project_id={PROJECT_A}",
                            headers=as_user("user-a"))
    assert blocked.status_code == 422 and blocked.json() == {"code": "PROJECT_CONTEXT_USES_ENVIRONMENT"}
    assert len(memory_store.rows) == 1


@pytest.mark.parametrize("body", [
    {"kind": "project_context", "key": "language", "value": "Java"},  # project_id 없음
    {"kind": "answer_preference", "key": "format", "value": "표", "project_id": PROJECT_A},
    {"kind": "answer_preference", "key": "format", "value": "표", "project_id": "*"},
    {"kind": "answer_preference", "key": "format", "value": "표", "user_id": "user-b"},  # 위조
    {"kind": "other", "key": "format", "value": "표"},
    {"kind": "answer_preference", "key": "format", "value": "x" * 301},
])
def test_invalid_scope_or_forged_fields_are_rejected(client, memory_store, body):
    response = save(client, "user-a", body)
    assert response.status_code == 422 and response.json() == {"code": "INVALID_REQUEST"}
    assert memory_store.rows == {}


def test_store_errors_map_to_codes_without_values(client, memory_store):
    sensitive = save(client, "user-a", {"kind": "answer_preference", "key": "token", "value": "sk-secret"})
    assert sensitive.status_code == 422 and "sk-secret" not in sensitive.text
    memory_store.fail = True
    down = client.get("/api/workflow/memories", headers=as_user("user-a"))
    assert down.status_code == 503 and down.json() == {"code": "MEMORY_STORE_UNAVAILABLE"}


def test_memory_store_missing_is_503(client):
    client.app.state.memory_store = None
    response = client.get("/api/workflow/memories", headers=as_user("user-a"))
    assert response.status_code == 503 and response.json() == {"code": "MEMORY_STORE_UNAVAILABLE"}


def test_delete_checks_origin(client, monkeypatch):
    monkeypatch.delenv("PASSWORD_AUTH_ORIGIN", raising=False)
    response = client.delete("/api/workflow/memories/answer_preference/format",
                             headers={**as_user("user-a"), "Origin": "https://evil.example"})
    assert response.status_code == 403 and response.json() == {"code": "ORIGIN_REJECTED"}


def test_screen_generate_injects_only_actor_memories_and_not_deleted_memory(
    memory_store, client, monkeypatch,
):
    """요청자 기억만 주입하고 화면에서 삭제한 기억은 다음 생성에 넣지 않는다."""
    import backend.main as main
    from backend.contracts import RemediationRequest
    from backend.workflow import graph_bridge

    memory_store.save(user_id="user-a", project_id="*", kind="answer_preference",
                      key="format", value="A_TABLE_MEMORY")
    memory_store.save(user_id="user-b", project_id="*", kind="answer_preference",
                      key="format", value="B_PROSE_MEMORY")
    captured = []

    class Stop(Exception):
        pass

    def fake_invoke(graph, command, *, config, context, execution_id, user_id, route):
        captured.append({"context": context, "user_id": user_id, "scope": command["scope"]})
        raise Stop

    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(main, "_invoke_workflow", fake_invoke)
    monkeypatch.setattr(graph_bridge, "_input", lambda state, project_id: RemediationRequest(
        project_id=project_id, task="fix_plan", finding_text="SQL 삽입 조치",
        code_snippet="query", code_analysis_required=True))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(graph=object(), memory_store=memory_store)),
                              state=SimpleNamespace())

    with pytest.raises(main.HTTPException):
        graph_bridge._call(request, "generate", "user-a", PROJECT_A, "exec-1", {}, {})

    memory_context = captured[0]["context"]["memory_context"]
    assert captured[0]["user_id"] == "user-a"
    assert captured[0]["scope"] == {"user_id": "user-a", "project_id": PROJECT_A}
    assert "A_TABLE_MEMORY" in memory_context and "B_PROSE_MEMORY" not in memory_context
    assert captured[0]["context"]["memory_count"] == 1

    deleted = client.delete(
        "/api/workflow/memories/answer_preference/format",
        headers=as_user("user-a"),
    )
    assert deleted.status_code == 204

    with pytest.raises(main.HTTPException):
        graph_bridge._call(request, "generate", "user-a", PROJECT_A, "exec-2", {}, {})

    assert captured[1]["context"]["memory_context"] == ""
    assert captured[1]["context"]["memory_count"] == 0
