"""검색 지표의 계산 결과와 경계 조건을 검증한다."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))
from metrics import mrr, ndcg_at_k, recall_at_k  # noqa: E402

GOLD = {"a", "b"}


def test_recall_same_but_mrr_differs():
    front, back = ["a", "b", "x", "y", "z"], ["x", "y", "a", "b", "z"]
    assert recall_at_k(front, GOLD, 5) == recall_at_k(back, GOLD, 5) == 1.0
    assert mrr(front, GOLD) == 1.0
    assert mrr(back, GOLD) == pytest.approx(1 / 3)


def test_one_gold_first_but_other_missed():
    r = ["a", "p", "q", "r", "s"]
    assert mrr(r, GOLD) == 1.0
    assert recall_at_k(r, GOLD, 5) == 0.5
    assert ndcg_at_k(r, GOLD, 5) == pytest.approx(0.61, abs=0.01)


def test_empty_gold_raises():
    with pytest.raises(ValueError):
        recall_at_k(["a"], set(), 5)


def test_no_hit_is_zero():
    assert mrr(["x"], GOLD) == 0.0
    assert ndcg_at_k(["x"], GOLD, 5) == 0.0
