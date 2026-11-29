"""D3 실험 2(사전 등록 #3): 질문→문서군 메타데이터 필터 뒤 RRF 상위 10을 잰다.

    python evals/run_filter.py dataset_v1.jsonl

BM25·dense 점수는 전체 코퍼스 기준 그대로 두고, 허용 문서군이 아닌 청크를 결과에서 뺀 뒤 각 상위 10을
베이스라인과 같은 RRF(K=60)로 합친다. 규칙은 evals/doc_filter.py. 베이스라인 결과와 문항별로 비교한다.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from doc_filter import allowed, route
from metrics import mrr, ndcg_at_k, recall_at_k
from retrievers import BM25, Dense, load_chunks, rrf
from run_baseline import KS, _dump, validate
from backend.services.artifact_identity import sha256_utf8_lf

EVALS = Path(__file__).resolve().parent


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = EVALS / argv[0]
    sha = sha256_utf8_lf(path)
    if json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") != sha:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1

    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    chunks = load_chunks()
    errs = validate(rows, {c["chunk_id"] for c in chunks})
    if errs:
        print("\n".join(errs))
        return 1
    src = {c["chunk_id"]: c["source_path"] for c in chunks}
    bm25, dense = BM25(chunks), Dense(chunks)
    base = {q["id"]: q for q in json.loads((EVALS / "results" / f"baseline_{path.stem}.json").read_text())["per_question"]}
    n = len(chunks)

    per_q, irr = [], []
    for r in rows:
        groups = route(r["input"])
        b = [(c, s) for c, s in bm25.search(r["input"], n) if allowed(src[c], groups)][:10]
        d = [(c, s) for c, s in dense.search(r["input"], n) if allowed(src[c], groups)][:10]
        ranked = rrf([[c for c, _ in b], [c for c, _ in d]], 10)
        if r["kind"] == "irrelevant":
            irr.append({"id": r["id"], "type": r["irrelevant_type"], "groups": sorted(groups),
                        "top1_bm25": b[0][1] if b else None, "top1_dense": d[0][1] if d else None})
            continue
        gold = set(r["gold_chunks"])
        m = {**{f"recall@{k}": recall_at_k(ranked, gold, k) for k in KS}, "mrr": mrr(ranked, gold),
             "ndcg@10": ndcg_at_k(ranked, gold, 10)}
        per_q.append({"id": r["id"], "groups": sorted(groups),
                      "gold_allowed": [allowed(src[g], groups) for g in sorted(gold)],
                      "gold": sorted(gold), "ranked": ranked, "metrics": m,
                      "baseline_rrf": base[r["id"]]["metrics"]["rrf"]})
    keys = per_q[0]["metrics"]
    summary = {"filter": {k: sum(q["metrics"][k] for q in per_q) / len(per_q) for k in keys},
               "baseline_rrf": {k: sum(q["baseline_rrf"][k] for q in per_q) / len(per_q) for k in keys}}
    diff = {"better": [q["id"] for q in per_q if q["metrics"]["recall@10"] > q["baseline_rrf"]["recall@10"]],
            "worse": [q["id"] for q in per_q if q["metrics"]["recall@10"] < q["baseline_rrf"]["recall@10"]]}

    kst = timezone(timedelta(hours=9))
    result = {
        "measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"),
        "dataset": path.name, "dataset_sha256": sha, "frozen": True, "unique_chunks": n,
        "config": {"filter": "evals/doc_filter.py (query keyword -> source_path group, no match = no filter)",
                   "fusion": "RRF K=60 of filtered bm25@10 + dense@10", "retrieved": 10, "unit": "chunk_id"},
        "summary_relevant_15": summary, "recall@10_changed": diff,
        "per_question": per_q, "irrelevant": irr,
    }
    out = EVALS / "results" / f"filter_{path.stem}.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'방식':13s}" + "".join(f"{k:>11s}" for k in keys))
    for name, s in summary.items():
        print(f"{name:13s}" + "".join(f"{v:11.3f}" for v in s.values()))
    for q in per_q:
        print(f"#{q['id']:>2} {','.join(q['groups']) or '(필터 없음)':28s} 정답 허용 {q['gold_allowed']} "
              f"R@10 {q['baseline_rrf']['recall@10']:.2f} -> {q['metrics']['recall@10']:.2f}")
    print("Recall@10 좋아짐", diff["better"], "나빠짐", diff["worse"])
    print("비관련 필터 적용", sum(bool(x["groups"]) for x in irr), "/", len(irr))
    print("저장:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
