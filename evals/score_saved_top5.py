"""저장된 검색 상위 5개(top5)를 동결 v2 정답 청크로 다시 채점한다(Recall@5, MRR@5). 키·네트워크 불필요.

v3 묶음 지표는 판정 회차(r1·r2·r3)에 따라 정답 묶음이 달라 여기서 계산하지 않는다(EVAL_REPORT 3-3절).

실행: python3 -I evals/score_saved_top5.py evals/results/lat02_stage2_20261116/lat02_retrieval_latency_v2.json
입력 JSON은 `per_case` 목록에 `id`, `kind`, `top5`가 있어야 한다(measure_retrieval_latency.py 출력 형식).
동결 평가셋 파일의 해시가 FROZEN.json과 다르면 멈춘다.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_frozen(name):
    path = os.path.join(HERE, name)
    # Match the UTF-8/LF fingerprint used by the other evaluation gates.
    with open(path, "rb") as handle:
        data = handle.read().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    expected = json.load(open(os.path.join(HERE, "FROZEN.json"), encoding="utf-8"))[name]["sha256"]
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit(f"{name} 해시가 FROZEN.json과 다릅니다")
    return {r["id"]: r for r in map(json.loads, data.decode("utf-8").splitlines()) if r["kind"] == "relevant"}


def score(per_case):
    v2 = load_frozen("dataset_v2.jsonl")
    rows = []
    for case in per_case:
        if case["id"] not in v2:
            continue
        top5 = case["top5"][:5]
        gold = v2[case["id"]]["gold_chunks"]
        first = next((i + 1 for i, c in enumerate(top5) if c in gold), None)
        rows.append({
            "id": case["id"],
            "v2_recall_at_5": sum(c in top5 for c in gold) / len(gold),
            "v2_first_gold_rank": first,
        })
    n = len(rows)
    mean = lambda key: round(sum(r[key] for r in rows) / n, 3)  # noqa: E731
    return {
        "n_relevant": n,
        "v2_recall_at_5": mean("v2_recall_at_5"),
        "v2_mrr_at_5": round(sum(1 / r["v2_first_gold_rank"] if r["v2_first_gold_rank"] else 0 for r in rows) / n, 3),
        "v2_recall_below_1": [r["id"] for r in rows if r["v2_recall_at_5"] < 1],
        "v2_no_gold_in_top5": [r["id"] for r in rows if r["v2_first_gold_rank"] is None],
        "per_case": rows,
    }


if __name__ == "__main__":
    saved = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps(score(saved["per_case"]), ensure_ascii=False, indent=1))
