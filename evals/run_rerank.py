"""D3 실험 1(사전 등록 #2): RRF 후보 50을 cross-encoder로 재정렬한 상위 10을 잰다.

    python evals/run_rerank.py dataset_v1.jsonl

후보: BM25·dense 각 50개를 RRF(K=60)로 합친 상위 50. 재정렬: BAAI/bge-reranker-v2-m3(로컬, max_length 512).
나머지(청크, 임베딩, BM25, 평가셋, 지표)는 run_baseline.py와 같다. 베이스라인 결과와 문항별로 비교한다.
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from metrics import mrr, ndcg_at_k, recall_at_k
from retrievers import BM25, Dense, load_chunks, pick_device, rrf
from run_baseline import KS, _dump, validate
from backend.services.artifact_identity import sha256_utf8_lf

EVALS = Path(__file__).resolve().parent
RERANKER = "BAAI/bge-reranker-v2-m3"
DEPTH = 50


def main(argv: list[str]) -> int:
    device_arg = argv[argv.index("--device") + 1] if "--device" in argv[:-1] else None
    names = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--device")]
    if len(names) != 1:
        print(__doc__)
        return 2
    path = EVALS / names[0]
    sha = sha256_utf8_lf(path)
    if json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") != sha:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1
    from sentence_transformers import CrossEncoder

    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    chunks = load_chunks()
    errs = validate(rows, {c["chunk_id"] for c in chunks})
    if errs:
        print("\n".join(errs))
        return 1
    text = {c["chunk_id"]: c["text"] for c in chunks}
    device = pick_device(device_arg)
    bm25, dense = BM25(chunks), Dense(chunks, device)
    ce = CrossEncoder(RERANKER, device=device, max_length=512)
    base = {q["id"]: q for q in json.loads((EVALS / "results" / f"baseline_{path.stem}.json").read_text())["per_question"]}

    per_q, irr_scores, secs = [], [], []
    for r in rows:
        pool = rrf([[c for c, _ in bm25.search(r["input"], DEPTH)],
                    [c for c, _ in dense.search(r["input"], DEPTH)]], DEPTH)
        t0 = time.perf_counter()
        scores = ce.predict([(r["input"], text[c]) for c in pool], batch_size=16)
        secs.append(time.perf_counter() - t0)
        order = sorted(zip(pool, map(float, scores)), key=lambda x: -x[1])
        ranked = [c for c, _ in order[:10]]
        if r["kind"] == "irrelevant":
            irr_scores.append({"id": r["id"], "type": r["irrelevant_type"], "top1_rerank": order[0][1]})
            continue
        gold = set(r["gold_chunks"])
        m = {**{f"recall@{k}": recall_at_k(ranked, gold, k) for k in KS}, "mrr": mrr(ranked, gold),
             "ndcg@10": ndcg_at_k(ranked, gold, 10)}
        per_q.append({"id": r["id"], "gold": sorted(gold), "ranked": ranked, "top1_rerank": order[0][1],
                      "metrics": m, "baseline_rrf": base[r["id"]]["metrics"]["rrf"]})
    keys = per_q[0]["metrics"]
    summary = {"rerank": {k: sum(q["metrics"][k] for q in per_q) / len(per_q) for k in keys},
               "baseline_rrf": {k: sum(q["baseline_rrf"][k] for q in per_q) / len(per_q) for k in keys}}
    diff = {"better": [q["id"] for q in per_q if q["metrics"]["recall@10"] > q["baseline_rrf"]["recall@10"]],
            "worse": [q["id"] for q in per_q if q["metrics"]["recall@10"] < q["baseline_rrf"]["recall@10"]]}

    kst = timezone(timedelta(hours=9))
    result = {
        "measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"),
        "dataset": path.name, "dataset_sha256": sha, "frozen": True, "unique_chunks": len(chunks),
        "config": {"candidates": f"RRF K=60 of bm25@{DEPTH} + dense@{DEPTH}, top {DEPTH}",
                   "reranker": f"{RERANKER} (local, {device}, max_length 512)", "retrieved": 10, "unit": "chunk_id"},
        "summary_relevant_15": summary, "recall@10_changed": diff,
        "rerank_seconds_per_query": {"mean": sum(secs) / len(secs), "max": max(secs)},
        "per_question": per_q, "irrelevant_top1_scores": irr_scores,
    }
    out = EVALS / "results" / f"rerank_{path.stem}.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'방식':13s}" + "".join(f"{k:>11s}" for k in keys))
    for name, s in summary.items():
        print(f"{name:13s}" + "".join(f"{v:11.3f}" for v in s.values()))
    print("Recall@10 좋아짐", diff["better"], "나빠짐", diff["worse"])
    print("재정렬 시간(초/질문) 평균 {mean:.2f}, 최대 {max:.2f}".format(**result["rerank_seconds_per_query"]))
    print("저장:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
