"""#14에 문서군 필터를 더한 조합을 저장 점수로 v1 관련 15건에서 잰다.

    python evals/run_14_filter.py v2벡터폴더 d3_14결과.json

#14 저장 점수와 evals/results/d3_14_filter_cache_dataset_v1.jsonl만 쓰며, 캐시에 없는 쌍이 나오면 호출하지 않고 멈춘다.
결과는 evals/results/d3_14_filter_dataset_v1.json에 저장한다.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
EMBED_MODEL = "voyageai/voyage-4"
KEYS = ("recall@5", "recall@10", "mrr", "ndcg@10")
CACHE = EVALS / "results" / "d3_14_filter_cache_dataset_v1.jsonl"


def main(v2_dir: Path, d3_14: Path) -> int:
    import numpy as np

    sys.path[:0] = [str(ROOT), str(EVALS)]
    import run_rerank_llm
    from backend.services.artifact_identity import sha256_utf8_lf
    from doc_filter import allowed, route
    from embed_compare import metrics, query_vectors, slug
    from retrievers import BM25, load_chunks, rrf
    from run_baseline import _dump

    path = EVALS / "dataset_v1.jsonl"
    sha = sha256_utf8_lf(path)
    if json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") != sha:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1
    rel = [r for r in map(json.loads, path.open(encoding="utf-8")) if r["kind"] == "relevant"]
    questions = [r["input"] for r in rel]
    chunks = load_chunks()
    ids = [c["chunk_id"] for c in chunks]
    src = {c["chunk_id"]: c["source_path"] for c in chunks}
    text = {c["chunk_id"]: c["text"] for c in chunks}
    mat = np.load(v2_dir / f"{slug(EMBED_MODEL)}.npy")
    order = np.argsort(-(query_vectors(EMBED_MODEL, questions) @ mat.T), axis=1)
    dense = {q: [ids[i] for i in order[j]] for j, q in enumerate(questions)}
    bm25 = BM25(chunks)
    bm = {q: [c for c, _ in bm25.search(q, len(chunks))] for q in questions}

    def pool(q, use_filter):
        groups = route(q) if use_filter else set()
        keep = lambda ranked: [c for c in ranked if allowed(src[c], groups)][:10]  # noqa: E731
        return rrf([keep(bm[q]), keep(dense[q])], 20)

    def rerank(candidates, q, scores):
        return [candidates[i] for i in sorted(range(len(candidates)), key=lambda i: (-scores[(q, candidates[i])], i))][:10]

    saved = {q["id"]: q for q in json.loads(d3_14.read_text())["per_question"]}
    scores = {(r["input"], c): s for r in rel for c, s in saved[r["id"]]["scores"].items()}
    for r in rel:
        if rerank(pool(r["input"], False), r["input"], scores) != saved[r["id"]]["ranked"]:
            print(f"#{r['id']}: #14 순위 재현 실패.")
            return 1

    run_rerank_llm.MAX_CALLS = 0  # 캐시에 없으면 Scorer가 호출 전에 예외를 낸다
    scorer = run_rerank_llm.Scorer(CACHE)
    pools = {r["id"]: pool(r["input"], True) for r in rel}
    for r in rel:
        for c in pools[r["id"]]:
            if (r["input"], c) not in scores:
                scores[(r["input"], c)] = scorer.score(r["input"], text[c])["score"]

    per_q = []
    for r in rel:
        ranked = rerank(pools[r["id"]], r["input"], scores)
        per_q.append({"id": r["id"], "groups": sorted(route(r["input"])), "pool_size": len(pools[r["id"]]), "ranked": ranked,
                      **metrics(ranked, set(r["gold_chunks"])), "scores": {c: scores[(r["input"], c)] for c in pools[r["id"]]}})
    summary = {k: sum(q[k] for q in per_q) / len(per_q) for k in KEYS}
    result = {"measured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"), "dataset": path.name,
              "dataset_sha256": sha, "frozen": True, "reranker": run_rerank_llm.MODEL, "fusion": "RRF K=60", "api_calls_this_run": 0,
              "summary_relevant_15": summary, "per_question": per_q}
    out = EVALS / "results" / "d3_14_filter_dataset_v1.json"
    out.write_text(_dump(result), encoding="utf-8")
    print({k: round(v, 3) for k, v in summary.items()})
    print("저장:", out)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3:
        sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
    print(__doc__)
    sys.exit(2)
