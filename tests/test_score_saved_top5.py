"""저장된 LAT-01·LAT-02 상위 5개를 동결 v2로 다시 채점한 값이 보고서와 같은지 확인한다(키 불필요)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("score_saved_top5", ROOT / "evals/score_saved_top5.py")
score_saved_top5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score_saved_top5)


def _score(rel):
    return score_saved_top5.score(json.loads((ROOT / rel).read_text(encoding="utf-8"))["per_case"])


def test_lat02_main_service_retrieval_v2_scores():
    got = _score("evals/results/lat02_stage2_20261116/lat02_retrieval_latency_v2.json")
    assert got["n_relevant"] == 25
    assert (got["v2_recall_at_5"], got["v2_mrr_at_5"]) == (0.857, 0.773)
    assert got["v2_recall_below_1"] == [1, 5, 13, 32, 34, 35, 36, 37]
    assert got["v2_no_gold_in_top5"] == []


def test_lat01_stage1_only_v2_scores():
    got = _score("evals/results/lat01_retrieval_latency_v2.json")
    assert (got["v2_recall_at_5"], got["v2_mrr_at_5"]) == (0.817, 0.581)
    assert got["v2_no_gold_in_top5"] == [4]
