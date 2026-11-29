"""저장된 동결 v2 검색 순위를 v3 초안 묶음 지표로 다시 채점한다. API 호출 없음.

    python3 evals/rescore_v3.py
"""
import json, sys
from pathlib import Path

EV = Path(__file__).resolve().parent
sys.path.insert(0, str(EV))
from metrics import mrr, recall_at_k  # noqa: E402
from metrics_groups import group_mrr, group_recall_at_k  # noqa: E402

R = EV / "results"
V3_PATH = EV / (sys.argv[1] if len(sys.argv) > 1 else "dataset_v3.draft.jsonl")
v3 = {r["id"]: r for r in map(json.loads, open(V3_PATH, encoding="utf-8")) if r["kind"] == "relevant"}
assert len(v3) == 25


def groups(r):
    return [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"]} for g in r["gold_groups"]]


def runs():
    ex = json.load(open(R / "retr_improve_explore.json"))
    yield "BM25 10 + dense 10 → gpt-4o-mini 재정렬 (이전 채택 #14+필터)", {o["id"]: o["ranked"] for o in ex["base_rows"]}
    yield "BM25 20 + dense 20 → gpt-4o-mini 재정렬", {o["id"]: o["ranked"] for o in ex["s1_rows"]}
    yield "BM25 20 + dense 20 → Cohere (현재)", {o["id"]: o["ranked"] for o in ex["rows"]}
    fu = json.load(open(R / "retr_improve_fusion.json"))
    yield "Cohere + RRF 순위 결합", {o["id"]: o["ranked"] for o in fu["rows"]}
    ce = json.load(open(R / "cand_expand_frozen.json"))
    yield "BM25 30 + dense 30 → Cohere", {o["id"]: o["n30"] for o in ce["rows"]}
    yield "BM25 50 + dense 50 → Cohere", {o["id"]: o["n50"] for o in ce["rows"]}


def score(rank):
    n = len(v3)
    rows = [(recall_at_k(rank[i], set(r["gold_chunks"]), 5), mrr(rank[i], set(r["gold_chunks"])),
             group_recall_at_k(rank[i], groups(r), 5), group_mrr(rank[i], groups(r))) for i, r in v3.items()]
    return [round(sum(x[j] for x in rows) / n, 3) for j in range(4)]


def main():
    out = []
    print("| 구성 | v2 Recall@5 | v2 MRR | v3 묶음 Recall@5 | v3 묶음 MRR |\n|---|---:|---:|---:|---:|")
    for name, rank in runs():
        assert set(rank) == set(v3), name
        s = score(rank)
        out.append({"config": name, "v2_r5": s[0], "v2_mrr": s[1], "v3_r5": s[2], "v3_mrr": s[3]})
        print(f"| {name} | {s[0]:.3f} | {s[1]:.3f} | {s[2]:.3f} | {s[3]:.3f} |")
    (R / f"rescore_{V3_PATH.stem}.json").write_text(json.dumps({"dataset": V3_PATH.name + " (미동결)", "rows": out}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
