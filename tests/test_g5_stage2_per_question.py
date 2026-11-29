"""G5 문항별 전후 비교(evals/g5_stage2_per_question.py) 시험. 외부 호출 없음."""
import pytest

from evals import g5_stage2_per_question as g5


def test_stage2_before_after_matches_d25_record_with_question_list():
    result = g5.compare()
    assert result["relevant_cases"] == 25
    assert result["summary"]["mrr"]["before"] == pytest.approx(0.7347, abs=5e-4)
    assert result["summary"]["mrr"]["after"] == pytest.approx(0.9033, abs=5e-4)
    assert result["summary"]["recall_at_5"]["before"] == result["summary"]["recall_at_5"]["after"]
    assert result["changed"]["mrr"]["improved"] == [5, 8, 9, 13, 14, 15, 31, 33, 37, 38]
    assert result["changed"]["mrr"]["regressed"] == []
    assert result["changed"]["recall_at_5"] == {"improved": [], "regressed": []}
