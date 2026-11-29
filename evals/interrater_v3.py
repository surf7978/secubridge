"""v3 정답 묶음 판정의 판정자 간 일치율(관측 일치율, Cohen's kappa)을 계산한다.

비교 쌍
- 곽호준 r1 대 하주성 표본 재판정(27건): 사람 대 사람. 기존 판정을 보고 한 재판정이라 블라인드가 아니다.
- 곽호준 r1 대 Claude AI 판정(101건): 사람 대 AI. AI가 r1을 본 뒤 판정해 독립이 아니다.
외부 호출 없음. 사용: python -m evals.interrater_v3 --output <jsonl>
"""
import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R1 = ROOT / "evals/v3_judgments_r1.json"
CROSS = ROOT / "evals/v3_crosscheck_r1.json"
AI = ROOT / "evals/results/exp_20261110/v3-build/v3_judgments_ai.json"
LABELS = ("인정", "부분", "불인정")


def _load_list(path: Path) -> dict[str, tuple[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {row["sheet"]: (row["verdict"], row["G"]) for row in data["items"]}


def _load_ai(path: Path) -> dict[str, tuple[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {sheet: (row[2], row[1]) for sheet, row in data["items"].items()}


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    if expected == 1:
        return None  # 한 범주만 나와 kappa를 정의할 수 없다
    return (observed - expected) / (1 - expected)


def compare(name: str, base: dict, other: dict) -> dict:
    sheets = sorted(set(base) & set(other))
    if not sheets:
        raise ValueError(f"NO_COMMON_SHEETS: {name}")
    va = [base[s][0] for s in sheets]
    vb = [other[s][0] for s in sheets]
    # 묶음 편입 여부(인정 대 그 외)와 대신하는 정답 G까지 같은지
    ia = ["in" if v == "인정" else "out" for v in va]
    ib = ["in" if v == "인정" else "out" for v in vb]
    full = sum(base[s] == other[s] for s in sheets)
    confusion = Counter(f"{base[s][0]}→{other[s][0]}" for s in sheets)
    return {
        "record_type": "pair", "pair": name, "n": len(sheets),
        "verdict_agree": sum(x == y for x, y in zip(va, vb)),
        "verdict_kappa": cohen_kappa(va, vb),
        "inclusion_agree": sum(x == y for x, y in zip(ia, ib)),
        "inclusion_kappa": cohen_kappa(ia, ib),
        "verdict_and_G_agree": full,
        "confusion": dict(sorted(confusion.items())),
        "disagreements": [{"sheet": s, "base": base[s], "other": other[s]}
                          for s in sheets if base[s] != other[s]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output
    r1 = _load_list(R1)
    unknown = {v for v, _ in r1.values()} - set(LABELS)
    if unknown:
        raise ValueError(f"UNKNOWN_LABEL: {unknown}")
    records = [
        compare("곽호준 r1 대 하주성 재판정", r1, _load_list(CROSS)),
        compare("곽호준 r1 대 Claude AI", r1, _load_ai(AI)),
    ]
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    for record in records:
        print(json.dumps({k: v for k, v in record.items() if k != "disagreements"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
