"""정답 묶음 단위 지표의 계산 결과와 경계 조건을 검증한다."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))
from metrics import mrr, recall_at_k  # noqa: E402
from metrics_groups import group_mrr, group_recall_at_k  # noqa: E402

GROUPS = [{"a", "a2", "a3"}, {"b"}]


def test_equivalent_chunk_counts_as_finding_group():
    assert group_recall_at_k(["a2", "x", "b", "y", "z"], GROUPS, 5) == 1.0
    assert group_mrr(["x", "a3", "b"], GROUPS) == 0.5


def test_same_group_counted_once():
    assert group_recall_at_k(["a", "a2", "a3", "x", "y"], GROUPS, 5) == 0.5


def test_singleton_groups_equal_chunk_metrics():
    ranked, gold = ["x", "b", "y", "a", "z", "w"], {"a", "b"}
    groups = [{"a"}, {"b"}]
    assert group_recall_at_k(ranked, groups, 5) == recall_at_k(ranked, gold, 5)
    assert group_mrr(ranked, groups) == mrr(ranked, gold)


def test_adding_equivalents_never_lowers_scores():
    ranked = ["x", "a2", "y", "b", "z", "a"]
    narrow = [{"a"}, {"b"}]
    for k in (1, 3, 5):
        assert group_recall_at_k(ranked, GROUPS, k) >= group_recall_at_k(ranked, narrow, k)
    assert group_mrr(ranked, GROUPS) >= group_mrr(ranked, narrow)


def test_no_hit_and_empty_inputs():
    assert group_recall_at_k(["x"], GROUPS, 5) == 0.0
    assert group_mrr([], GROUPS) == 0.0
    with pytest.raises(ValueError):
        group_recall_at_k(["a"], [], 5)
    with pytest.raises(ValueError):
        group_mrr(["a"], [set()])
