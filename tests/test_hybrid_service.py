"""검색기 벡터 로딩, 서비스 함수, 그래프 연결과 평가 기록을 외부 호출 없이 확인한다 (AC-22, AC-23)."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest
from langgraph.checkpoint.memory import MemorySaver

from backend.graph.build import build_graph
from backend.rag import hybrid
from backend.rag.hybrid import SearchResult

_ROOT = Path(__file__).resolve().parents[1]


def _vectors(tmp_path, ids, *, recorded_ids=None):
    import numpy as np

    np.save(tmp_path / "voyageai__voyage-4.npy", np.eye(len(ids), dtype="float32"))
    digest = sha256("\n".join(recorded_ids or ids).encode()).hexdigest()
    (tmp_path / "voyageai__voyage-4.json").write_text(json.dumps({"ids_sha256": digest}))


def test_dense_search_ranks_by_cosine(tmp_path, monkeypatch):
    _vectors(tmp_path, ["a", "b", "c"])
    monkeypatch.setenv("DENSE_VECTOR_DIR", str(tmp_path))
    monkeypatch.setattr(hybrid.llm, "embed", lambda texts, *, model: {"vectors": [[0, 3, 1]]})
    assert hybrid.dense_ranked("질의", ["a", "b", "c"])[:2] == ["b", "c"]


def test_dense_search_rejects_vectors_from_another_corpus(tmp_path, monkeypatch):
    _vectors(tmp_path, ["a", "b"], recorded_ids=["a", "other"])
    monkeypatch.setenv("DENSE_VECTOR_DIR", str(tmp_path))
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_k: pytest.fail("must not embed"))
    with pytest.raises(hybrid.DenseUnavailable):
        hybrid.dense_ranked("질의", ["a", "b"])


def test_dense_search_requires_configured_directory(monkeypatch):
    monkeypatch.delenv("DENSE_VECTOR_DIR", raising=False)
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_k: pytest.fail("must not embed"))
    with pytest.raises(hybrid.DenseUnavailable):
        hybrid.dense_ranked("질의", ["a"])


def test_service_search_without_vectors_is_visible_and_makes_no_external_call(monkeypatch):
    monkeypatch.delenv("DENSE_VECTOR_DIR", raising=False)
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_k: pytest.fail("no external call"))
    monkeypatch.setattr(hybrid.llm, "complete", lambda *_a, **_k: pytest.fail("no external call"))
    monkeypatch.setattr(hybrid.llm, "rerank", lambda *_a, **_k: pytest.fail("no external call"))
    result = hybrid.hybrid_retrieve("SQL 삽입 조치", question="SQL 삽입 약점 조치", k=5)
    assert len(result) == 5
    assert result.degraded == "bm25_only"
    assert {hit["retrieval_method"] for hit in result} == {"bm25_only"}


def test_personal_modal_search_never_uses_paid_vectors(tmp_path, monkeypatch):
    monkeypatch.setenv("SECU_LLM_PROVIDER", "modal")
    monkeypatch.setenv("DENSE_VECTOR_DIR", str(tmp_path))
    monkeypatch.delenv("LOCAL_RAG_ROOT", raising=False)
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setattr(hybrid, "_dense_matrix", lambda *_: pytest.fail("no paid index"))
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_k: pytest.fail("no paid embedding"))
    monkeypatch.setattr(hybrid.llm, "rerank", lambda *_a, **_k: pytest.fail("no paid reranking"))

    hybrid.warm_dense_vectors()
    result = hybrid.hybrid_retrieve("SQL 삽입 조치", question="SQL 삽입 약점 조치", k=5)

    assert len(result) == 5
    assert {hit["retrieval_method"] for hit in result} == {"bm25_only"}


def test_personal_modal_search_uses_matching_cache_and_one_local_rerank(tmp_path, monkeypatch):
    import numpy as np

    models = hybrid.local_models
    searcher, _ = hybrid.load_index()
    path, _ = models.vector_path(tmp_path, hybrid.CHUNKS, searcher.ids)
    matrix = np.zeros((len(searcher.ids), models.DIMENSIONS), dtype="float32")
    matrix[:, 0] = 1
    np.save(path, matrix)
    calls = []

    def rerank(root, query, documents):
        assert root == tmp_path
        calls.append((query, documents))
        return list(range(len(documents)))

    monkeypatch.setenv("SECU_LLM_PROVIDER", "modal")
    monkeypatch.setenv("LOCAL_RAG_ROOT", str(tmp_path))
    monkeypatch.setattr(models, "encode", lambda *_: matrix[:1])
    monkeypatch.setattr(models, "rerank", rerank)
    monkeypatch.setattr(hybrid.llm, "embed", lambda *_a, **_k: pytest.fail("no paid embedding"))
    monkeypatch.setattr(hybrid.llm, "rerank", lambda *_a, **_k: pytest.fail("no paid reranking"))

    result = hybrid.hybrid_retrieve("SQL 삽입 조치", question="SQL 삽입 약점 조치", k=5)

    assert len(calls) == 1 and all(doc.startswith("문서: ") for doc in calls[0][1])
    assert len(result) == 5 and result.degraded is None
    assert result.rerank_calls == 1 and result.rerank_cost_usd == 0


def test_demo_mode_filters_and_records_degradation_but_keeps_recording_label(monkeypatch):
    monkeypatch.delenv("DENSE_VECTOR_DIR", raising=False)
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", True)
    result = hybrid.hybrid_retrieve("감리 절차", question="감리 절차", k=5)
    assert result.degraded == "bm25_only"
    assert {hit["retrieval_method"] for hit in result} == {"bm25"}
    assert all(hit["source_path"].startswith(("nia/", "law/")) for hit in result)


def _hit(chunk_id="chunk-a"):
    text = "PreparedStatement binds SQL parameters."
    return {
        "chunk_id": chunk_id, "doc_id": "synthetic-hybrid", "source_sha256": "a" * 64,
        "text": text, "text_sha256": sha256(text.encode()).hexdigest(),
        "retrieval_method": "hybrid_rrf",
    }


def _graph(retriever=None):
    return build_graph(
        retriever=retriever, checkpointer=MemorySaver(),
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture"},
        evidence_grader=lambda **_kwargs: {"sufficient": False, "reason": "test"},
        query_rewriter=lambda *, current_query, **_kwargs: f"{current_query} 재작성",
        approval_recorder=lambda *_args: None,
    )


_INPUT = {
    "task": "map_standard", "question": "원 질문",
    "scope": {"user_id": "user-a", "project_id": "hybrid-project"},
}


def test_graph_accumulates_rerank_usage_over_three_searches_and_keeps_degraded():
    outcomes = iter([(None, 20, 0.01), ("rerank_failed", 20, 0.01), (None, 20, 0.01)])

    def retriever(_query, *, k):
        degraded, calls, cost = next(outcomes)
        return SearchResult([_hit()], degraded=degraded, rerank_calls=calls, rerank_cost_usd=cost)

    result = _graph(retriever).invoke(
        _INPUT, config={"configurable": {"thread_id": "hybrid-usage"}}, context={},
    )
    assert result["retrieval_attempts"] == 3
    assert result["rerank_calls"] == 60
    assert result["rerank_cost_usd"] == pytest.approx(0.03)
    assert result["retrieval_degraded"] == "rerank_failed"


def test_graph_default_search_filters_by_original_question(monkeypatch):
    calls = []

    def fake(query, *, question, k):
        calls.append((query, question, k))
        return SearchResult([_hit()])

    monkeypatch.setattr(hybrid, "hybrid_retrieve", fake)
    _graph().invoke(_INPUT, config={"configurable": {"thread_id": "hybrid-default"}}, context={})
    assert calls[0] == ("원 질문", "원 질문", 5)
    assert calls[1] == ("원 질문 재작성", "원 질문", 5)


def test_plain_list_retriever_records_no_degradation():
    result = _graph(lambda _query, *, k: [_hit()]).invoke(
        _INPUT, config={"configurable": {"thread_id": "hybrid-plain"}}, context={},
    )
    assert result["retrieval_degraded"] is None
    assert result["rerank_calls"] == 0


def test_trace_allowlists_accept_new_retrieval_methods():
    from backend.services import langfuse_service as trace

    assert {"hybrid_rerank", "hybrid_rrf", "bm25_only"} <= trace._RETRIEVAL_METHODS
    assert {"llm_relevance", "cohere_relevance"} <= trace._SCORE_NAMES


def test_evaluation_records_degradation_and_marks_case_invalid():
    sys.path.insert(0, str(_ROOT / "evals"))
    from single_agent_baseline_contracts import case_result

    clean = case_result(1, "fix_plan", {"rerank_calls": 20, "rerank_cost_usd": 0.01}, {}, None)
    assert clean["retrieval_degraded"] is None
    assert clean["valid_for_scoring"] is True
    assert clean["rerank_calls"] == 20
    assert clean["rerank_cost_usd"] == 0.01
    degraded = case_result(2, "fix_plan", {"retrieval_degraded": "bm25_only"}, {}, None)
    assert degraded["retrieval_degraded"] == "bm25_only"
    assert degraded["valid_for_scoring"] is False


def test_service_search_sends_titled_candidates_to_cohere_then_reorders_top_k(monkeypatch):
    calls = []

    def rerank(query, documents, *, model):
        calls.append((query, documents, model))
        return {"scores": list(range(len(documents))), "cost_usd": 0.003}

    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setattr(hybrid, "dense_ranked", lambda _query, ids: list(ids))
    monkeypatch.setattr(hybrid.llm, "rerank", rerank)
    result = hybrid.hybrid_retrieve("SQL 삽입 조치", question="SQL 삽입 약점 조치", k=5)
    assert len(calls) == 2
    query, documents, model = calls[0]
    assert (query, model) == ("SQL 삽입 조치", "cohere/rerank-4-pro")
    assert 20 <= len(documents) <= 40
    assert all(doc.startswith("문서: ") for doc in documents)
    # 2단계는 1단계 상위 5(점수 큰 순 = 마지막 후보부터)만 같은 입력 형식으로 rerank-5-fast에 보낸다.
    query2, documents2, model2 = calls[1]
    assert (query2, model2) == ("SQL 삽입 조치", "cohere/rerank-5-fast")
    assert documents2 == documents[::-1][:5]
    assert result.degraded is None and result.rerank_calls == 2
    assert result.rerank_cost_usd == pytest.approx(0.006)
    assert {hit["retrieval_method"] for hit in result} == {"hybrid_rerank"}
    # 2단계 점수도 입력 순서대로 커지므로 1단계 5위가 최종 1위가 된다.
    assert [hit["score"] for hit in result] == [4, 3, 2, 1, 0]


def test_retrieval_trace_model_id_passes_langfuse_identifier_check(monkeypatch):
    from backend.services.langfuse_service import _safe_identifier

    seen = {}
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setattr(hybrid, "dense_ranked", lambda _query, ids: list(ids))
    monkeypatch.setattr(hybrid.llm, "rerank", lambda q, docs, *, model: {
        "scores": list(range(len(docs))), "cost_usd": 0.0})
    monkeypatch.setattr(hybrid, "record_retrieval_trace", lambda **kw: seen.update(kw))
    hybrid.hybrid_retrieve("SQL 삽입 조치", question="SQL 삽입 약점 조치", k=5)
    # 식별자 규칙을 어기면 Langfuse 검색 기록이 예외 없이 버려진다.
    assert _safe_identifier(seen["model_id"])
    assert hybrid.COHERE_REORDER_MODEL in seen["model_id"]
