"""채운 v2 정답 가림 재판정 시트를 원래 정답과 비교해 판정자 간 일치율을 계산한다.

원래 판정은 정답/정답 아님 두 값이므로, 재판정의 "정답"만 정답으로 보고 "부분"·"아님"은 정답 아님으로
묶어 Cohen's kappa를 낸다. 3범주 분포와 불일치 목록도 남긴다. 외부 호출 없음.

    python -m evals.score_v2_gold_recheck --sheet <채운 md> --key <정답표 json> --output <jsonl>
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path



def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if expected == 1 else (observed - expected) / (1 - expected)


LABELS = ("정답", "부분", "아님")
CANDIDATE = re.compile(r"^### 후보 (C\d{3}) ")
ROW = re.compile(r"^\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*$")


def parse_sheet(text: str) -> dict[str, dict]:
    """후보 번호마다 표의 첫 데이터 행(판정, 이유)을 읽는다."""
    found, current, seen_header = {}, None, 0
    for line in text.splitlines():
        match = CANDIDATE.match(line)
        if match:
            current, seen_header = match.group(1), 0
            continue
        if current is None or not line.startswith("|"):
            continue
        seen_header += 1
        if seen_header <= 2:  # 머리 행과 구분 행
            continue
        verdict, reason = ROW.match(line).groups()
        found[current] = {"verdict": verdict, "reason": reason}
        current = None
    return found


def score(sheet: dict[str, dict], key: dict) -> list[dict]:
    items = key["items"]
    missing = sorted(set(items) - set(sheet))
    unknown = sorted(s for s, row in sheet.items() if row["verdict"] and row["verdict"] not in LABELS)
    if missing or unknown:
        raise ValueError(f"SHEET_INVALID missing={missing} unknown_label={unknown}")
    judged = sorted(s for s in items if sheet[s]["verdict"])
    if not judged:
        raise ValueError("NO_JUDGMENTS")
    original = ["정답" if items[s]["is_gold"] else "정답 아님" for s in judged]
    recheck = ["정답" if sheet[s]["verdict"] == "정답" else "정답 아님" for s in judged]
    by_origin = Counter((items[s]["origin"], sheet[s]["verdict"]) for s in judged)
    summary = {
        "record_type": "summary", "candidates": len(items), "judged": len(judged),
        "questions_judged": len({items[s]["qid"] for s in judged}),
        "agree": sum(a == b for a, b in zip(original, recheck)),
        "kappa_binary": cohen_kappa(original, recheck),
        "gold_marked_정답": sum(1 for s in judged if items[s]["is_gold"] and sheet[s]["verdict"] == "정답"),
        "gold_total": sum(1 for s in judged if items[s]["is_gold"]),
        "non_gold_marked_정답": sum(1 for s in judged if not items[s]["is_gold"] and sheet[s]["verdict"] == "정답"),
        "non_gold_total": sum(1 for s in judged if not items[s]["is_gold"]),
        "origin_by_verdict": {f"{o}→{v}": n for (o, v), n in sorted(by_origin.items())},
    }
    disagreements = [
        {"record_type": "disagreement", "sheet": s, "qid": items[s]["qid"], "chunk_id": items[s]["chunk_id"],
         "origin": items[s]["origin"], "recheck": sheet[s]["verdict"], "reason": sheet[s]["reason"]}
        for s, a, b in zip(judged, original, recheck) if a != b
    ]
    return [summary, *disagreements]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sheet", required=True, type=Path)
    ap.add_argument("--key", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    records = score(parse_sheet(args.sheet.read_text(encoding="utf-8")),
                    json.loads(args.key.read_text(encoding="utf-8")))
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(records[0], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
