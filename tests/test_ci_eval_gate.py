from evals.ci_eval_gate import regression_drops
import pytest


def test_score_drop_at_two_percentage_points_fails():
    baseline = {"recall_at_5": 0.25, "mrr": 0.20}
    current = {"recall_at_5": 0.23, "mrr": 0.20}
    assert regression_drops(baseline, current) == pytest.approx({"recall_at_5": 0.02})


def test_score_drop_below_two_percentage_points_passes():
    baseline = {"recall_at_5": 0.25, "mrr": 0.20}
    current = {"recall_at_5": 0.231, "mrr": 0.19}
    assert regression_drops(baseline, current) == {}


def test_improved_or_unchanged_scores_pass():
    baseline = {"recall_at_5": 0.25, "mrr": 0.20}
    current = {"recall_at_5": 0.30, "mrr": 0.20}
    assert regression_drops(baseline, current) == {}


def test_live_v2_bm25_gate_matches_baseline():
    """실제 동결 v2·공식 청크로 서비스 BM25를 돌려 기준값 대비 하락이 없는지 본다(모델 호출 없음)."""
    from evals.ci_eval_gate import evaluate

    result = evaluate()
    assert result["status"] == "passed", result["regression_drops"]


def test_live_gate_fails_when_retriever_ranking_is_reversed(monkeypatch):
    """변이 시험: 검색기 순위가 뒤집히면(상위 10개 역순) 같은 게이트가 실패로 판정해야 한다."""
    import evals.ci_eval_gate as gate

    original = gate.retrieve
    monkeypatch.setattr(gate, "retrieve", lambda question, *, k: original(question, k=k)[::-1])
    result = gate.evaluate()
    assert result["status"] == "failed"
    assert result["regression_drops"]
