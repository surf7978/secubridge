"""기본 그래프→서비스 검색→재정렬 경로를 외부 모델 호출 없이 검사한다."""
import pytest
from langgraph.checkpoint.memory import MemorySaver

from backend.graph.build import build_graph
from backend.rag import hybrid


def _graph():
    return build_graph(
        checkpointer=MemorySaver(),
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "CI fixture"},
        evidence_grader=lambda **_kw: {"sufficient": False, "reason": "CI stop"},
        query_rewriter=lambda *, current_query, **_kw: current_query,
        approval_recorder=lambda *_args: None,
    )


@pytest.mark.parametrize(
    "fail_model", [None, hybrid.COHERE_RERANK_MODEL, hybrid.COHERE_REORDER_MODEL],
    ids=["hybrid-rerank", "rerank-fallback", "reorder-fallback"],
)
def test_default_service_search_path_and_fallback(monkeypatch, fail_model):
    calls = []
    dense_calls = []
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)

    def dense(query, ids):
        dense_calls.append((query, len(ids)))
        return list(ids[:20])

    monkeypatch.setattr(hybrid, "dense_ranked", dense)
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_kw: pytest.fail("unexpected embed"))
    monkeypatch.setattr(hybrid.llm, "complete", lambda *_a, **_kw: pytest.fail("unexpected LLM"))

    def rerank(query, documents, *, model):
        calls.append((query, documents, model))
        if model == fail_model:
            raise RuntimeError("synthetic provider failure")
        return {"scores": list(range(len(documents))), "cost_usd": 0.003}

    monkeypatch.setattr(hybrid.llm, "rerank", rerank)
    state = _graph().invoke(
        {
            "task": "map_standard", "question": "SQL 삽입 약점 조치",
            "scope": {"user_id": "ci-user", "project_id": "ci-project"},
        },
        config={"configurable": {"thread_id": f"service-gate-{fail_model}"}},
        context={},
    )

    # 1단계 rerank-4-pro가 실패하면 2단계를 부르지 않는다. 그 밖에는 상위 5개 순서만 rerank-5-fast로 다시 매긴다.
    stage1_fails = fail_model == hybrid.COHERE_RERANK_MODEL
    expected_calls = 1 if stage1_fails else 2
    assert len(calls) == expected_calls
    assert len(dense_calls) == 1 and dense_calls[0][0] == "SQL 삽입 약점 조치"
    query, documents, model = calls[0]
    assert query == "SQL 삽입 약점 조치"
    assert model == hybrid.COHERE_RERANK_MODEL == "cohere/rerank-4-pro"
    assert documents and all(doc.startswith("문서: ") for doc in documents)
    if not stage1_fails:
        _, reorder_docs, reorder_model = calls[1]
        assert reorder_model == hybrid.COHERE_REORDER_MODEL == "cohere/rerank-5-fast"
        assert len(reorder_docs) == 5 and set(reorder_docs) <= set(documents)
    assert state["retrieval_attempts"] == 1
    assert state["rerank_calls"] == expected_calls
    assert len(state["retrieval_hits"]) == 5
    assert {hit["retrieval_method"] for hit in state["retrieval_hits"]} == {
        "hybrid_rrf" if stage1_fails else "hybrid_rerank"
    }
    by_id = hybrid.load_index()[1]
    top_id = state["retrieval_hits"][0]["chunk"]["chunk_id"]
    if fail_model is None:
        # 2단계 점수가 가장 높은 문서(마지막 입력)가 1위가 된다.
        assert hybrid.rerank_document(by_id[top_id]) == calls[1][1][-1]
    elif fail_model == hybrid.COHERE_REORDER_MODEL:
        # 2단계가 실패하면 1단계 1위(1단계 마지막 입력)를 그대로 쓴다.
        assert hybrid.rerank_document(by_id[top_id]) == documents[-1]
    expected_degraded = {None: None, hybrid.COHERE_RERANK_MODEL: "rerank_failed",
                         hybrid.COHERE_REORDER_MODEL: "reorder_failed"}[fail_model]
    assert state["retrieval_degraded"] == expected_degraded
    assert state["rerank_cost_usd"] == (pytest.approx(0.006) if fail_model is None else None)
