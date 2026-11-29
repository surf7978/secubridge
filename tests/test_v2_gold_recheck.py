import pytest

from evals.score_v2_gold_recheck import parse_sheet, score

SHEET = """## 문항 Q01 (평가셋 #3)

### 후보 C001 `doc-1-c00001` — a.pdf

> 본문

| 판정 (정답/부분/아님) | 이유 |
|---|---|
| 정답 | 직접 있음 |

### 후보 C002 `doc-1-c00002` — a.pdf

> 본문 | 표 기호가 섞인 줄

| 판정 (정답/부분/아님) | 이유 |
|---|---|
| 부분 | 일부 |

### 후보 C003 `doc-2-c00001` — b.pdf

| 판정 (정답/부분/아님) | 이유 |
|---|---|
| 아님 | |
"""

KEY = {"items": {
    "C001": {"qid": 3, "chunk_id": "doc-1-c00001", "origin": "gold", "is_gold": True},
    "C002": {"qid": 3, "chunk_id": "doc-1-c00002", "origin": "gold", "is_gold": True},
    "C003": {"qid": 3, "chunk_id": "doc-2-c00001", "origin": "control", "is_gold": False},
}}


def test_parse_reads_first_data_row_per_candidate():
    parsed = parse_sheet(SHEET)
    assert {k: v["verdict"] for k, v in parsed.items()} == {"C001": "정답", "C002": "부분", "C003": "아님"}


def test_score_treats_partial_as_not_gold_and_lists_disagreement():
    summary, *rest = score(parse_sheet(SHEET), KEY)
    assert summary["judged"] == 3 and summary["agree"] == 2
    assert summary["gold_marked_정답"] == 1 and summary["gold_total"] == 2
    assert [r["sheet"] for r in rest] == ["C002"]


def test_score_rejects_unknown_label():
    with pytest.raises(ValueError, match="unknown_label"):
        score(parse_sheet(SHEET.replace("| 아님 |", "| 모름 |")), KEY)
