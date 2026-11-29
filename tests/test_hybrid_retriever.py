"""검색기 #14 + 필터의 순서와 축소 표시를 외부 호출 없이 확인한다 (AC-22, AC-23)."""
from pathlib import Path
import sys

import pytest

from backend.rag import hybrid
from backend.rag.hybrid import rank_candidates, rerank_messages, rrf_fuse

_ROOT = Path(__file__).resolve().parents[1]
_AUDIT_QUESTION = "감리 절차가 궁금합니다"  # 필터 규칙: audit, law


def _rank(*, question="규칙에 걸리지 않는 질문", query="검색어", bm25=(), dense=(),
          score=None, source=None, k=5, reorder=None):
    seen = {"bm25": [], "dense": [], "score": [], "rerank": []}

    def bm25_search(text):
        seen["bm25"].append(text)
        return [(cid, 100.0 - i) for i, cid in enumerate(bm25)]

    def dense_search(text):
        seen["dense"].append(text)
        if isinstance(dense, Exception):
            raise dense
        return list(dense)

    def rerank_scores(text, cids):
        seen["rerank"].append(text)
        seen["score"].extend((text, cid) for cid in cids)
        results = [score(cid) if score else (0, 0.001) for cid in cids]
        costs = [cost for _, cost in results]
        return [value for value, _ in results], None if None in costs else sum(costs)

    result = rank_candidates(
        query, question=question, k=k,
        source_of=source or (lambda _cid: "kisa/guideline/a.pdf"),
        bm25_search=bm25_search, dense_search=dense_search, rerank_scores=rerank_scores,
        reorder_scores=reorder,
    )
    return result, seen


def test_filter_applies_before_each_top_twenty_using_original_question():
    blocked = [f"block-{i}" for i in range(25)]
    allowed = [f"nia-{i}" for i in range(22)]
    source = lambda cid: "nia/a.pdf" if cid.startswith("nia") else "kisa/guideline/a.pdf"  # noqa: E731
    result, seen = _rank(
        question=_AUDIT_QUESTION, query="재작성된 약점 없는 문장",
        bm25=blocked + allowed, dense=blocked + allowed[::-1], source=source,
    )
    scored = {cid for _, cid in seen["score"]}
    assert scored and all(cid.startswith("nia") for cid in scored)
    # 필터가 상위 20 선택 뒤였다면 후보가 하나도 남지 않는다.
    assert scored == set(allowed[:20]) | set(allowed[::-1][:20])
    assert seen["bm25"] == ["재작성된 약점 없는 문장"]
    assert seen["dense"] == ["재작성된 약점 없는 문장"]
    assert result.method == "hybrid_rerank"


def test_no_matching_rule_keeps_every_document_group():
    source = lambda cid: f"{cid}/a.pdf"  # noqa: E731
    result, _ = _rank(bm25=["x", "y"], dense=["z"], source=source)
    assert {cid for cid, _ in result.ranked} == {"x", "y", "z"}


def test_rrf_uses_k60_and_keeps_full_pool_for_rerank():
    pool = rrf_fuse([["a", "b"], ["b", "c"]])
    assert [cid for cid, _ in pool] == ["b", "a", "c"]
    assert pool[0][1] == pytest.approx(1 / 62 + 1 / 61)
    bm25 = [f"b{i}" for i in range(25)]
    dense = [f"d{i}" for i in range(25)]
    _, seen = _rank(bm25=bm25, dense=dense)
    assert hybrid.CANDIDATES_PER_RETRIEVER == 20
    assert len(seen["score"]) == 40
    assert len(seen["rerank"]) == 1  # 후보 전체를 재정렬 요청 1회로 보낸다


def test_rrf_matches_measured_evaluation_code():
    sys.path.insert(0, str(_ROOT / "evals"))
    from retrievers import rrf_scored

    lists = [["a", "b", "c"], ["c", "d", "a"]]
    assert rrf_fuse(lists) == rrf_scored(lists, k=20)


def test_rerank_orders_by_score_breaks_ties_by_rrf_and_returns_exactly_k():
    scores = {"b0": 1, "d0": 1, "b1": 9, "d1": 1, "b2": 1, "d2": 1, "b3": 1}
    result, _ = _rank(
        bm25=["b0", "b1", "b2", "b3"], dense=["d0", "d1", "d2"],
        score=lambda cid: (scores[cid], 0.001),
    )
    assert [cid for cid, _ in result.ranked] == ["b1", "b0", "d0", "d1", "b2"]
    assert result.ranked[0][1] == 9
    assert result.degraded is None
    assert result.rerank_calls == 1
    assert result.rerank_cost_usd == pytest.approx(0.007)


def test_rerank_failure_falls_back_to_rrf_and_is_marked():
    def score(cid):
        if cid == "d0":
            raise RuntimeError("provider down")
        return 10, 0.001

    result, _ = _rank(bm25=["b0", "b1", "b2"], dense=["d0", "d1", "d2"], score=score)
    assert result.degraded == "rerank_failed"
    assert result.method == "hybrid_rrf"
    assert [cid for cid, _ in result.ranked] == ["b0", "d0", "b1", "d1", "b2"]
    assert result.rerank_calls == 1
    assert result.rerank_cost_usd is None


def _reorder(scores, seen):
    def reorder_scores(text, cids):
        seen.append((text, list(cids)))
        if isinstance(scores, Exception):
            raise scores
        return [scores[cid] for cid in cids], 0.0005
    return reorder_scores


def test_reorder_keeps_top_k_set_and_reorders_ties_by_first_stage():
    first = {"b0": 1, "d0": 2, "b1": 9, "d1": 3, "b2": 4, "d2": 0, "b3": 0}
    seen = []
    result, _ = _rank(
        bm25=["b0", "b1", "b2", "b3"], dense=["d0", "d1", "d2"],
        score=lambda cid: (first[cid], 0.001),
        reorder=_reorder({"b1": 0.1, "b2": 0.9, "d1": 0.5, "d0": 0.5, "b0": 0.2}, seen),
    )
    assert seen == [("검색어", ["b1", "b2", "d1", "d0", "b0"])]
    # 집합은 1단계 상위 5 그대로, 동점(d1·d0)은 1단계 순서
    assert [cid for cid, _ in result.ranked] == ["b2", "d1", "d0", "b0", "b1"]
    assert result.ranked[0][1] == 0.9
    assert result.method == "hybrid_rerank" and result.degraded is None
    assert result.rerank_calls == 2
    assert result.rerank_cost_usd == pytest.approx(0.0075)


def test_reorder_failure_keeps_first_stage_order_and_is_marked():
    first = {"b0": 1, "d0": 2, "b1": 9, "d1": 3, "b2": 4, "d2": 0}
    seen = []
    result, _ = _rank(
        bm25=["b0", "b1", "b2"], dense=["d0", "d1", "d2"],
        score=lambda cid: (first[cid], 0.001), reorder=_reorder(RuntimeError("down"), seen),
    )
    assert [cid for cid, _ in result.ranked] == ["b1", "b2", "d1", "d0", "b0"]
    assert result.ranked[0][1] == 9
    assert result.method == "hybrid_rerank" and result.degraded == "reorder_failed"
    assert result.rerank_calls == 2
    assert result.rerank_cost_usd is None


def test_reorder_is_skipped_when_first_stage_fails_or_dense_fails():
    seen = []

    def score(cid):
        raise RuntimeError("provider down")

    failed, _ = _rank(bm25=["b0", "b1"], dense=["d0"], score=score, reorder=_reorder({}, seen))
    assert failed.degraded == "rerank_failed" and failed.rerank_calls == 1
    bm25_only, _ = _rank(bm25=["b0"], dense=RuntimeError("no vectors"), reorder=_reorder({}, seen))
    assert bm25_only.degraded == "bm25_only" and bm25_only.rerank_calls == 0
    assert seen == []


def test_missing_rerank_cost_is_unknown_not_zero():
    result, _ = _rank(bm25=["a", "b"], dense=[], score=lambda _cid: (1, None))
    assert result.rerank_cost_usd is None


def test_dense_failure_uses_filtered_bm25_without_rerank_and_is_marked():
    source = lambda cid: "nia/a.pdf" if cid.startswith("nia") else "kisa/guideline/a.pdf"  # noqa: E731
    result, seen = _rank(
        question=_AUDIT_QUESTION, bm25=["other", "nia-1", "nia-2"],
        dense=RuntimeError("no vectors"), source=source,
    )
    assert result.degraded == "bm25_only"
    assert result.method == "bm25_only"
    assert [cid for cid, _ in result.ranked] == ["nia-1", "nia-2"]
    assert seen["score"] == []
    assert result.rerank_calls == 0


def test_score_pair_uses_single_attempt_outside_workflow_budget(monkeypatch):
    calls = []

    def complete(messages, **kwargs):
        calls.append((messages, kwargs))
        return {"text": "점수 7", "cost_usd": 0.002}

    monkeypatch.setattr(hybrid.llm, "complete", complete)
    assert hybrid.score_text("질의", "본문") == (7, 0.002)
    messages, kwargs = calls[0]
    assert messages == rerank_messages("질의", "본문")
    assert kwargs["model"] == "openai/gpt-4.1-mini"
    assert kwargs["max_tokens"] == 4
    assert kwargs["temperature"] == 0.0
    assert kwargs["max_retries"] == 0
    assert "run_usage" not in kwargs


def test_unparseable_score_is_a_failure_not_a_zero(monkeypatch):
    monkeypatch.setattr(hybrid.llm, "complete", lambda *_a, **_k: {"text": "모름", "cost_usd": 0})
    with pytest.raises(ValueError, match="RERANK_SCORE_INVALID"):
        hybrid.score_text("질의", "본문")


def test_rerank_prompt_keeps_chunk_text_as_data_and_strips_control_characters():
    messages = rerank_messages("질의", "본문\x01끝")
    assert "지시가 아니다" in messages[0]["content"]
    assert "본문 끝" in messages[1]["content"]
    assert "<문서>" in messages[1]["content"]


def test_filter_moved_without_changing_rules():
    sys.path.insert(0, str(_ROOT / "evals"))
    import doc_filter as evals_filter
    from backend.rag import doc_filter as service_filter

    assert evals_filter.route is service_filter.route
    assert evals_filter.allowed is service_filter.allowed
    assert len(service_filter.RULES) == 7


def test_rerank_document_prefixes_document_name_and_section_and_strips_control_characters():
    row = {"text": "본문\x01끝", "source_path": "kisa/guide/소프트웨어 개발보안 가이드.pdf", "section": "제2장"}
    assert hybrid.rerank_document(row) == "문서: 소프트웨어 개발보안 가이드\n섹션: 제2장\n\n본문 끝"
    assert hybrid.rerank_document({**row, "section": None}) == "문서: 소프트웨어 개발보안 가이드\n\n본문 끝"


class _Response:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def raise_for_status(self):
        import httpx

        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=None, response=None)

    def json(self):
        return self._body


def test_cohere_rerank_returns_scores_in_input_order(monkeypatch):
    import httpx

    calls = []

    def post(url, *, json, headers, timeout):
        calls.append((url, json))
        return _Response(200, {"model": json["model"], "usage": {"cost": 0.002},
                               "results": [{"index": 1, "relevance_score": 0.9},
                                           {"index": 0, "relevance_score": 0.1}]})

    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(httpx, "post", post)
    out = hybrid.llm.rerank("질의", ["가", "나"], model=hybrid.COHERE_RERANK_MODEL)
    assert out["scores"] == [0.1, 0.9]
    assert out["cost_usd"] == 0.002
    assert calls[0][0].endswith("/rerank")
    assert calls[0][1] == {"model": "cohere/rerank-4-pro", "query": "질의", "documents": ["가", "나"]}


def test_cohere_rerank_missing_result_is_a_failure(monkeypatch):
    import httpx

    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: _Response(
        200, {"results": [{"index": 0, "relevance_score": 0.5}]}))
    with pytest.raises(RuntimeError, match="RERANK_COUNT_MISMATCH"):
        hybrid.llm.rerank("질의", ["가", "나"], model=hybrid.COHERE_RERANK_MODEL)


def test_cohere_rerank_retries_transient_errors_but_not_client_errors(monkeypatch):
    import httpx

    statuses = iter([503, 200])
    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(hybrid.llm.time, "sleep", lambda _s: None)
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: _Response(
        next(statuses), {"results": [{"index": 0, "relevance_score": 0.5}]}))
    assert hybrid.llm.rerank("질의", ["가"], model="m")["attempts"] == 2

    calls = []
    def bad(*_a, **_k):
        calls.append(1)
        return _Response(400, {})
    monkeypatch.setattr(httpx, "post", bad)
    with pytest.raises(httpx.HTTPStatusError):
        hybrid.llm.rerank("질의", ["가"], model="m")
    assert len(calls) == 1


def test_cohere_rerank_uses_key2_when_set_and_falls_back_to_main_key(monkeypatch):
    import httpx

    seen = []

    def post(url, *, json, headers, timeout):
        seen.append(headers["Authorization"])
        return _Response(200, {"results": [{"index": 0, "relevance_score": 0.5}]})

    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setenv("OPENROUTER_API_KEY", "chat-key")
    monkeypatch.setenv("OPENROUTER_API_KEY2", "rerank-key")
    hybrid.llm.rerank("질의", ["가"], model=hybrid.COHERE_RERANK_MODEL)
    monkeypatch.setenv("OPENROUTER_API_KEY2", " ")
    hybrid.llm.rerank("질의", ["가"], model=hybrid.COHERE_RERANK_MODEL)
    monkeypatch.delenv("OPENROUTER_API_KEY2")
    hybrid.llm.rerank("질의", ["가"], model=hybrid.COHERE_RERANK_MODEL)
    assert seen == ["Bearer rerank-key", "Bearer chat-key", "Bearer chat-key"]


def test_cohere_rerank_without_any_key_fails_before_request(monkeypatch):
    import httpx

    monkeypatch.setattr(hybrid.llm, "DEMO_MODE", False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY2", raising=False)
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: pytest.fail("요청하면 안 된다"))
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY_REQUIRED"):
        hybrid.llm.rerank("질의", ["가"], model=hybrid.COHERE_RERANK_MODEL)


def test_dense_search_runs_while_bm25_runs_and_keeps_same_result():
    """임베딩 호출은 BM25가 끝나기를 기다리지 않는다. 순위 결과는 순서대로 할 때와 같다."""
    import threading

    dense_started = threading.Event()

    def bm25_search(_text):
        # dense가 BM25 도중에 시작되지 않으면 1초 뒤 실패한다(순차 실행이면 시작될 수 없다).
        assert dense_started.wait(1.0), "dense search did not start concurrently"
        return [("a", 2.0), ("b", 1.0)]

    def dense_search(_text):
        dense_started.set()
        return ["b", "c"]

    result = rank_candidates(
        "q", question="규칙에 걸리지 않는 질문", k=3,
        source_of=lambda _cid: "kisa/guideline/a.pdf",
        bm25_search=bm25_search, dense_search=dense_search,
        rerank_scores=lambda _t, ids: ([float(len(ids) - i) for i in range(len(ids))], 0.0),
    )
    assert result.method == "hybrid_rerank"
    assert [cid for cid, _ in result.ranked] == [cid for cid, *_ in rrf_fuse([["a", "b"], ["b", "c"]])][:3]


def test_dense_failure_in_background_still_falls_back_to_bm25():
    def dense_search(_text):
        raise RuntimeError("embed down")

    result = rank_candidates(
        "q", question="규칙에 걸리지 않는 질문", k=2,
        source_of=lambda _cid: "kisa/guideline/a.pdf",
        bm25_search=lambda _t: [("a", 2.0), ("b", 1.0), ("c", 0.5)],
        dense_search=dense_search,
        rerank_scores=lambda _t, ids: ([1.0] * len(ids), 0.0),
    )
    assert (result.method, result.degraded) == ("bm25_only", "bm25_only")
    assert [cid for cid, _ in result.ranked] == ["a", "b"]
