"""Verify per-user long-term memory isolation against disposable PostgreSQL."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


_TEST_AUTH_SECRET = "g4-memory-isolation-test-signing-key-not-for-production"
_PROJECT_ID = "g4-memory-isolation-project"


def _database_url() -> str:
    value = os.getenv("G4_TEST_DATABASE_URL", "").strip()
    if not value:
        pytest.skip("Set G4_TEST_DATABASE_URL to a disposable g4_test_* PostgreSQL database")
    parsed = urlsplit(value)
    database = unquote(parsed.path.lstrip("/"))
    if parsed.scheme not in {"postgres", "postgresql"} or not database.startswith("g4_test_"):
        pytest.fail("G4_TEST_DATABASE_URL must point to a dedicated g4_test_* database")
    return value


@pytest.fixture
def memory_store():
    from backend.memory import create_memory_store

    pool, store = create_memory_store(
        _database_url(), Path(__file__).resolve().parents[1] / "db" / "02_user_memories.sql",
    )
    try:
        yield store
    finally:
        pool.close()


def _token(user_id: str, project_ids: list[str]) -> str:
    return jwt.encode(
        {"sub": user_id, "project_ids": project_ids, "exp": 2_000_000_000},
        _TEST_AUTH_SECRET,
        algorithm="HS256",
    )


def _headers(user_id: str, project_ids: list[str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(user_id, project_ids)}"}


def test_memory_api_isolated_by_authenticated_user_and_project(memory_store, monkeypatch):
    import backend.main as main

    monkeypatch.setenv("AUTH_SECRET", _TEST_AUTH_SECRET)
    monkeypatch.setattr(main.app.state, "memory_store", memory_store, raising=False)
    client = TestClient(main.app)

    case_id = uuid4().hex
    user_a = f"synthetic-user-a-{case_id}"
    user_b = f"synthetic-user-b-{case_id}"
    project_a_only = f"synthetic-project-a-{case_id}"
    shared_key = f"shared-{case_id}"
    a_only_key = f"a-only-{case_id}"
    a_value = f"A_PRIVATE_MEMORY_{case_id}"
    b_value = f"B_PRIVATE_MEMORY_{case_id}"

    headers_a = _headers(user_a, [_PROJECT_ID, project_a_only])
    headers_b = _headers(user_b, [_PROJECT_ID])

    for headers, key, value in (
        (headers_a, shared_key, a_value),
        (headers_b, shared_key, b_value),
        (headers_a, a_only_key, f"A_ONLY_{case_id}"),
    ):
        response = client.put("/v1/memories", headers=headers, json={
            "kind": "project_context", "project_id": _PROJECT_ID,
            "key": key, "value": value,
        })
        assert response.status_code == 200

    for headers, value in (
        (headers_a, f"A_PREFERENCE_{case_id}"),
        (headers_b, f"B_PREFERENCE_{case_id}"),
    ):
        response = client.put("/v1/memories", headers=headers, json={
            "kind": "answer_preference", "key": f"tone-{case_id}", "value": value,
        })
        assert response.status_code == 200

    list_a = client.get(
        "/v1/memories", headers=headers_a, params={"project_id": _PROJECT_ID},
    )
    list_b = client.get(
        "/v1/memories", headers=headers_b, params={"project_id": _PROJECT_ID},
    )
    assert list_a.status_code == list_b.status_code == 200
    values_a = {item["key"]: item["value"] for item in list_a.json()["items"]}
    values_b = {item["key"]: item["value"] for item in list_b.json()["items"]}
    assert values_a[shared_key] == a_value
    assert values_a[a_only_key] == f"A_ONLY_{case_id}"
    assert values_a[f"tone-{case_id}"] == f"A_PREFERENCE_{case_id}"
    assert shared_key in values_b and values_b[shared_key] == b_value
    assert a_only_key not in values_b
    assert values_b[f"tone-{case_id}"] == f"B_PREFERENCE_{case_id}"
    assert a_value not in repr(list_b.json())

    other_project = client.get(
        "/v1/memories", headers=headers_a, params={"project_id": project_a_only},
    )
    assert other_project.status_code == 200
    other_project_values = {item["key"]: item["value"] for item in other_project.json()["items"]}
    assert shared_key not in other_project_values
    assert other_project_values[f"tone-{case_id}"] == f"A_PREFERENCE_{case_id}"
    assert client.get(
        "/v1/memories", headers=headers_b, params={"project_id": project_a_only},
    ).status_code == 403

    # Even for the same project and key, B can only delete B's own row.
    assert client.delete(
        f"/v1/memories/project_context/{shared_key}", headers=headers_b,
        params={"project_id": _PROJECT_ID},
    ).status_code == 204
    remaining_a = client.get(
        "/v1/memories", headers=headers_a, params={"project_id": _PROJECT_ID},
    ).json()["items"]
    assert any(item["key"] == shared_key and item["value"] == a_value for item in remaining_a)
    assert client.delete(
        f"/v1/memories/project_context/{a_only_key}", headers=headers_b,
        params={"project_id": _PROJECT_ID},
    ).status_code == 404

    # Ownership is derived from the token; callers cannot choose another user_id.
    spoof = client.put("/v1/memories", headers=headers_b, json={
        "kind": "project_context", "project_id": _PROJECT_ID,
        "key": f"spoof-{case_id}", "value": "SPOOF_ATTEMPT", "user_id": user_a,
    })
    assert spoof.status_code == 422
    assert not any(item["value"] == "SPOOF_ATTEMPT" for item in memory_store.list_for(
        user_id=user_a, project_id=_PROJECT_ID,
    ))


def test_memory_store_deletion_scopes_preserve_unrelated_memory(memory_store):
    case_id = uuid4().hex
    user_a = f"synthetic-delete-user-a-{case_id}"
    user_b = f"synthetic-delete-user-b-{case_id}"
    project_1 = f"synthetic-delete-project-1-{case_id}"
    project_2 = f"synthetic-delete-project-2-{case_id}"

    memory_store.save(
        user_id=user_a, project_id=project_1, kind="project_context",
        key="stack", value="Java project one",
    )
    memory_store.save(
        user_id=user_a, project_id=project_2, kind="project_context",
        key="stack", value="Java project two",
    )
    memory_store.save(
        user_id=user_a, project_id="*", kind="answer_preference",
        key="format", value="Concise table",
    )
    memory_store.save(
        user_id=user_b, project_id=project_1, kind="project_context",
        key="stack", value="Python project one",
    )

    assert memory_store.delete_project_memories(user_id=user_a, project_id=project_1) == 1
    project_1_after_delete = memory_store.list_for(user_id=user_a, project_id=project_1)
    assert [(item["kind"], item["key"], item["value"]) for item in project_1_after_delete] == [
        ("answer_preference", "format", "Concise table"),
    ]
    assert memory_store.list_for(user_id=user_a, project_id=project_2)[0]["value"] == (
        "Java project two"
    )
    assert memory_store.list_for(user_id=user_b, project_id=project_1)[0]["value"] == (
        "Python project one"
    )

    assert memory_store.delete_user_memories(user_id=user_a) == 2
    assert memory_store.list_for(user_id=user_a, project_id=project_1) == []
    assert memory_store.list_for(user_id=user_a, project_id=project_2) == []
    assert memory_store.list_for(user_id=user_b, project_id=project_1)[0]["value"] == (
        "Python project one"
    )


def _age_memory(store, *, user_id: str, project_id: str, key: str, days: int) -> None:
    with store.pool.connection() as connection:
        connection.execute(
            """UPDATE public.user_memories
               SET updated_at = now() - make_interval(days => %s)
               WHERE user_id = %s AND project_id = %s AND key = %s""",
            (days, user_id, project_id, key),
        )


def _stored_keys(store, *, user_id: str) -> set[tuple[str, str]]:
    with store.pool.connection() as connection:
        rows = connection.execute(
            "SELECT project_id, key FROM public.user_memories WHERE user_id = %s",
            (user_id,),
        ).fetchall()
    return {(row["project_id"], row["key"]) for row in rows}


def test_project_context_expires_after_ttl_but_answer_preference_does_not(memory_store):
    from backend.memory import PROJECT_CONTEXT_TTL_DAYS

    case_id = uuid4().hex
    user_id = f"synthetic-ttl-user-{case_id}"
    project_id = f"synthetic-ttl-project-{case_id}"
    for kind, scope, key in (
        ("project_context", project_id, "old"),
        ("project_context", project_id, "fresh"),
        ("answer_preference", "*", "format"),
    ):
        memory_store.save(
            user_id=user_id, project_id=scope, kind=kind, key=key, value=f"value {key}",
        )
    _age_memory(
        memory_store, user_id=user_id, project_id=project_id, key="old",
        days=PROJECT_CONTEXT_TTL_DAYS,
    )
    _age_memory(
        memory_store, user_id=user_id, project_id=project_id, key="fresh",
        days=PROJECT_CONTEXT_TTL_DAYS - 1,
    )
    _age_memory(memory_store, user_id=user_id, project_id="*", key="format", days=365)

    items = memory_store.list_for(user_id=user_id, project_id=project_id)

    assert [(item["kind"], item["key"]) for item in items] == [
        ("project_context", "fresh"),
        ("answer_preference", "format"),
    ]
    assert _stored_keys(memory_store, user_id=user_id) == {(project_id, "fresh"), ("*", "format")}
    memory_store.delete_user_memories(user_id=user_id)


def test_expired_project_context_does_not_count_toward_scope_limit(memory_store):
    from backend.memory import MAX_MEMORIES_PER_SCOPE, PROJECT_CONTEXT_TTL_DAYS

    case_id = uuid4().hex
    user_id = f"synthetic-ttl-limit-user-{case_id}"
    project_id = f"synthetic-ttl-limit-project-{case_id}"
    for index in range(MAX_MEMORIES_PER_SCOPE):
        memory_store.save(
            user_id=user_id, project_id=project_id, kind="project_context",
            key=f"k{index}", value=f"value {index}",
        )
    _age_memory(
        memory_store, user_id=user_id, project_id=project_id, key="k0",
        days=PROJECT_CONTEXT_TTL_DAYS + 1,
    )

    memory_store.save(
        user_id=user_id, project_id=project_id, kind="project_context",
        key="new", value="saved after expiry",
    )

    keys = {key for _, key in _stored_keys(memory_store, user_id=user_id)}
    assert "k0" not in keys
    assert "new" in keys
    assert len(keys) == MAX_MEMORIES_PER_SCOPE
    memory_store.delete_user_memories(user_id=user_id)


def test_graph_receives_only_requesting_users_memory_and_checkpoints_exclude_it(
    memory_store, monkeypatch,
):
    from backend import main
    from backend.contracts import Scope
    from backend.graph.build import build_graph
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.graph.llm_adapters import create_workflow_adapters
    from backend.graph.retrieval import normalize_hits
    from hashlib import sha256

    case_id = uuid4().hex
    user_a = f"synthetic-graph-user-a-{case_id}"
    user_b = f"synthetic-graph-user-b-{case_id}"
    key = f"graph-context-{case_id}"
    sentinel_a = f"A_GRAPH_PRIVATE_{case_id}"
    sentinel_b = f"B_GRAPH_PRIVATE_{case_id}"
    for user_id, value in ((user_a, sentinel_a), (user_b, sentinel_b)):
        memory_store.save(
            user_id=user_id, project_id=_PROJECT_ID, kind="project_context",
            key=key, value=value,
        )

    text = "Synthetic official evidence supports a bounded remediation."
    chunk_id = f"synthetic-g4-memory-{case_id}"
    hits = normalize_hits([{
        "chunk_id": chunk_id, "doc_id": "synthetic-g4-memory",
        "source_sha256": "a" * 64, "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1, "score": 1.0, "retrieval_method": "synthetic",
    }])

    from backend.graph import llm_adapters

    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setenv("AUTH_SECRET", _TEST_AUTH_SECRET)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "0")
    monkeypatch.setenv("MULTI_AGENT_ENABLED", "0")

    captured: list[tuple[str, dict, bool]] = []

    def fake_invoke(schema, *, prompt_name, payload, capture_content=True, **_kwargs):
        captured.append((prompt_name, dict(payload), capture_content))
        if prompt_name == "verify":
            return schema.model_validate({"valid": True, "reason": "synthetic verification"})
        return schema.model_validate({"claims": [{
            "text": "Synthetic evidence supports this remediation.",
            "citation_ids": [chunk_id],
        }]})

    monkeypatch.setattr(llm_adapters, "_invoke_structured", fake_invoke)
    adapters = create_workflow_adapters()
    database_url = _database_url()
    checkpoint_pool = ConnectionPool(
        conninfo=database_url, min_size=1, max_size=4,
        kwargs={"autocommit": True, "row_factory": dict_row}, open=False,
    )
    checkpoint_pool.open(wait=True)
    try:
        monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
        checkpointer = PostgresSaver(checkpoint_pool)
        checkpointer.setup()
        graph = build_graph(
            task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
            retriever=lambda _question, *, k: hits[:k],
            checkpointer=checkpointer,
            evidence_grader=lambda **_kwargs: {
                "sufficient": True,
                "reason": "synthetic evidence supports the request",
                "chunk_reviews": [{
                    "chunk_id": chunk_id,
                    "support": "direct",
                    "reason": "synthetic candidate directly supports the request",
                }],
                "requirements": [{
                    "requirement_id": "synthetic-remediation",
                    "requirement": "Provide a synthetic evidence-based remediation.",
                    "conditions": [],
                    "support": "supported",
                    "evidence_chunk_ids": [chunk_id],
                    "reason": "synthetic candidate supports the request",
                }],
            },
            query_rewriter=lambda **_kwargs: pytest.fail("sufficient evidence must not rewrite"),
            standard_mapping_agent=adapters["standard_mapping_agent"],
            fix_plan_agent=adapters["fix_plan_agent"],
            recheck_agent=adapters["recheck_agent"],
            verifier=adapters["verifier"],
            approval_recorder=lambda *_args: None,
            standard_evidence_agent=lambda *_args, **_kwargs: pytest.fail("single-agent route only"),
            remediation_recheck_agent=lambda *_args, **_kwargs: pytest.fail("single-agent route only"),
        )

        monkeypatch.setattr(main.app.state, "memory_store", memory_store, raising=False)
        monkeypatch.setattr(main.app.state, "graph", graph, raising=False)
        client = TestClient(main.app)
        response_results = []
        for user_id, own_sentinel, other_sentinel in (
            (user_a, sentinel_a, sentinel_b),
            (user_b, sentinel_b, sentinel_a),
        ):
            response = client.post(
                "/v1/remediation/answer",
                headers=_headers(user_id, [_PROJECT_ID]),
                json={
                    "project_id": _PROJECT_ID,
                    "task": "fix_plan",
                    "finding_text": "Provide a synthetic evidence-based remediation.",
                },
            )
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "pending_approval"
            assert body["mode"] == "live"
            assert own_sentinel not in response.text
            assert other_sentinel not in response.text
            assert body["claims"][0]["citations"][0]["chunk_id"] == chunk_id

            scope = Scope(user_id=user_id, project_id=_PROJECT_ID)
            config = project_checkpoint_config(scope, body["execution_id"])
            snapshot = graph.get_state(config)
            assert snapshot.values["scope"]["user_id"] == user_id
            assert "memory_context" not in snapshot.values
            assert own_sentinel not in repr(snapshot.values)
            assert other_sentinel not in repr(snapshot.values)
            response_results.append((own_sentinel, other_sentinel))

        role_payloads = [item for item in captured if item[0] == "fix_plan"]
        verifier_payloads = [item for item in captured if item[0] == "verify"]
        assert len(role_payloads) == len(verifier_payloads) == 2
        for (_, payload, capture_content), (own, other) in zip(
            role_payloads, response_results, strict=True,
        ):
            assert own in payload["memory_context"]
            assert other not in payload["memory_context"]
            assert capture_content is False
        assert all("memory_context" not in payload for _, payload, _ in verifier_payloads)
    finally:
        checkpoint_pool.close()


@pytest.mark.parametrize("delete_scope", ["single", "project", "user"])
def test_deleted_memory_is_not_reinjected_into_next_prompt(memory_store, delete_scope):
    """삭제한 기억이 다음 질문의 프롬프트 맥락에 다시 들어가지 않는지 확인한다."""
    from types import SimpleNamespace

    from backend.contracts import Scope
    from backend.main import _memory_prompt_for_request, _runtime_context

    case_id = uuid4().hex
    user_id = f"synthetic-reinject-user-{case_id}"
    project_id = f"synthetic-reinject-project-{case_id}"
    marker = f"REINJECT_MARKER_{case_id}"
    memory_store.save(
        user_id=user_id, project_id=project_id, kind="project_context",
        key="stack", value=f"Java {marker}",
    )
    memory_store.save(
        user_id=user_id, project_id=project_id, kind="project_context",
        key="framework", value="Spring kept",
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(memory_store=memory_store)))
    scope = Scope(user_id=user_id, project_id=project_id)

    before = _runtime_context(memory_prompt=_memory_prompt_for_request(request, scope))
    assert marker in before["memory_context"]

    if delete_scope == "single":
        memory_store.delete(user_id=user_id, project_id=project_id, kind="project_context", key="stack")
    elif delete_scope == "project":
        memory_store.delete_project_memories(user_id=user_id, project_id=project_id)
    else:
        memory_store.delete_user_memories(user_id=user_id)

    after = _runtime_context(memory_prompt=_memory_prompt_for_request(request, scope))
    assert marker not in (after.get("memory_context") or "")
    if delete_scope == "single":
        assert "Spring kept" in after["memory_context"]
    else:
        assert not after.get("memory_context")
