"""서비스 기본 경로 점수 게이트(evals/ci_service_gate.py) 시험. 외부 호출 없음."""
import pytest

import evals.ci_service_gate as gate
from backend.rag import hybrid


def test_service_gate_reproduces_recorded_d25_scores():
    result = gate.evaluate()
    assert result["status"] == "passed", result["regression_drops"]
    assert result["current_metrics"]["recall_at_5"] == pytest.approx(0.8973, abs=5e-4)
    assert result["current_metrics"]["mrr"] == pytest.approx(0.9033, abs=5e-4)
    assert result["unscored_candidates"] == 0 and result["degraded"] == []


def test_service_gate_fails_when_stage2_reorder_is_dropped(monkeypatch):
    """변이: 2단계 재정렬이 빠지면 MRR이 1단계 값(약 0.735)으로 떨어져 실패해야 한다."""
    original = hybrid.rank_candidates
    monkeypatch.setattr(hybrid, "rank_candidates", lambda *a, **kw: original(*a, **{**kw, "reorder_scores": None}))
    result = gate.evaluate()
    assert result["status"] == "failed"
    assert "mrr" in result["regression_drops"]


def test_service_gate_fails_when_dense_is_lost(monkeypatch):
    """변이: 벡터 경로가 빠져 BM25만 남으면(bm25_only) 실패해야 한다."""
    monkeypatch.setattr(gate, "VECTOR_DIR", gate.ROOT / "missing-vectors")
    result = gate.evaluate()
    assert result["status"] == "failed"
    assert result["degraded"] == ["bm25_only"]


def test_service_gate_fails_when_bm25_changes(monkeypatch):
    """변이: BM25 b를 0으로 바꾸면 녹화에 없는 후보가 들어와 실패해야 한다(점수 평균은 같을 수 있다)."""
    searcher, _ = hybrid.load_index()
    monkeypatch.setattr(searcher, "b", 0.0)
    result = gate.evaluate()
    assert result["unscored_candidates"] > 0
    assert result["status"] == "failed"


def test_regression_threshold_is_two_points():
    assert gate.regression_drops({"recall_at_5": 0.9, "mrr": 0.9}, {"recall_at_5": 0.88, "mrr": 0.89}) == \
        pytest.approx({"recall_at_5": 0.02})
