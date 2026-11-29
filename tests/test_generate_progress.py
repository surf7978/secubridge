"""수정안 작성 진행 조회(docs/specs/generate-progress.md AC)."""
from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.workflow import generate_progress
from backend.workflow.api import router

OWNER, OTHER, PROJECT, REQUEST = "owner-1", "other-1", "p1", "req-12345678"


def _hit(title, start, end, text="본문은 내보내지 않는다", chunk_id="c-secret"):
    return {"chunk": {"chunk_id": chunk_id, "document_title": title, "page_start": start,
                      "page_end": end, "text": text}, "rank": 1, "score": 0.9}


class _Store:
    def __init__(self, rows):
        self.rows, self.reads = rows, 0

    @contextmanager
    def connection(self, write=False):
        store = self

        class _Db:
            def execute(self, _sql, params):
                store.reads += 1
                row = store.rows.get(tuple(params))
                return SimpleNamespace(fetchone=lambda: row)

        yield _Db()


class _Graph:
    def __init__(self, snapshot):
        self.snapshot, self.configs = snapshot, []

    def get_state(self, config):
        self.configs.append(config)
        return self.snapshot


def _client(snapshot, rows=None, actor=OWNER):
    generate_progress.clear_cache()
    app = FastAPI()
    app.include_router(router)
    store = _Store(rows if rows is not None else {(PROJECT, OWNER, REQUEST): {"execution_id": "exec-1"}})
    graph = _Graph(snapshot)
    app.state.graph = graph
    app.state.workflow_engine = SimpleNamespace(store=store, require_langgraph=True)
    app.state.workflow_identity_provider = lambda _request: actor
    return TestClient(app), store, graph


def _get(client, request_id=REQUEST):
    return client.get(f"/api/workflow/projects/{PROJECT}/actions/generate/progress",
                      params={"request_id": request_id})


def test_unknown_request_is_queued_without_reading_checkpoint():
    client, _store, graph = _client(SimpleNamespace(values={"x": 1}, next=(), tasks=()), rows={})
    response = _get(client)
    assert response.status_code == 200
    assert response.json() == {"stage": "queued", "done": False, "candidates": [], "evidence": None}
    assert graph.configs == []


def test_other_actor_request_is_queued_like_unknown():
    client, _store, graph = _client(SimpleNamespace(values={"x": 1}, next=(), tasks=()), actor=OTHER)
    assert _get(client).json()["stage"] == "queued"
    assert graph.configs == []


def test_after_retrieval_shows_titles_only_and_grading_stage():
    snapshot = SimpleNamespace(values={"retrieval_hits": [_hit(f"문서{i}", i + 1, i + 2) for i in range(7)]},
                               next=("grade_evidence",), tasks=())
    client, _store, _graph = _client(snapshot)
    body = _get(client).json()
    assert body["stage"] == "grading" and body["done"] is False and body["evidence"] is None
    assert body["candidates"][0] == {"document_title": "문서0", "page_start": 1, "page_end": 2}
    assert len(body["candidates"]) == generate_progress.MAX_CANDIDATES
    assert "본문" not in str(body) and "c-secret" not in str(body)


def test_after_grading_reports_requirement_counts_without_text():
    review = {"sufficient": True, "reason": "비밀 이유", "chunk_reviews": [],
              "requirements": [{"support": "supported", "requirement": "요구 문장"},
                               {"support": "partial"}, {"support": "unsupported"}, {"support": "supported"}]}
    snapshot = SimpleNamespace(values={"retrieval_hits": [_hit("문서", None, None)], "evidence_review": review},
                               next=("g4_multi_agent",), tasks=())
    client, _store, _graph = _client(snapshot)
    body = _get(client).json()
    assert body["stage"] == "multi_agent"
    assert body["evidence"] == {"sufficient": True, "supported": 2, "partial": 1, "unsupported": 1}
    assert "비밀 이유" not in str(body) and "요구 문장" not in str(body)


def test_pending_approval_interrupt_is_done():
    task = SimpleNamespace(interrupts=({"kind": "remediation_draft_approval"},))
    snapshot = SimpleNamespace(values={"status": "pending_approval"}, next=("approval_interrupt",), tasks=(task,))
    client, _store, _graph = _client(snapshot)
    body = _get(client).json()
    assert (body["stage"], body["done"]) == ("done", True)


def test_execution_id_is_cached_after_first_lookup():
    snapshot = SimpleNamespace(values={"x": 1}, next=("retrieve",), tasks=())
    client, store, graph = _client(snapshot)
    _get(client)
    _get(client)
    assert store.reads == 1 and len(graph.configs) == 2


@pytest.mark.parametrize("bad", ["short", "has space 123", "x" * 101])
def test_invalid_request_id_is_rejected(bad):
    client, _store, _graph = _client(SimpleNamespace(values={}, next=(), tasks=()))
    assert _get(client, bad).status_code == 422


def test_non_langgraph_store_is_queued():
    client, store, _graph = _client(SimpleNamespace(values={"x": 1}, next=(), tasks=()))
    client.app.state.workflow_engine = SimpleNamespace(store=store, require_langgraph=False)
    assert _get(client).json()["stage"] == "queued"
    assert store.reads == 0
