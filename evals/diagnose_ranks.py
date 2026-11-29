"""D3 실패 진단: 후보를 넓게(k=50) 뽑아 관련 질문마다 정답 청크의 순위를 본다 (1주 14강).

    python evals/diagnose_ranks.py dataset_v1.jsonl

검색기는 베이스라인과 같다(BM25, KURE-v1, RRF K=60). 코드는 바꾸지 않고 후보 수만 늘린다.
RRF는 BM25·dense 각 상위 50개를 합치므로 베이스라인(각 10개 합침)의 상위 10과 다를 수 있다.
분류(문항 단위, 정답 청크 중 가장 높은 순위 기준):
  top10      : 10등 안 (이미 맞힘)
  rerankable : 11~50등 (후보에는 있음 → 리랭킹으로 고칠 수 있는 유형)
  missing    : 50등 밖 (후보에도 없음 → 검색기·청킹·필터 문제)
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from retrievers import BM25, Dense, load_chunks, rrf
from run_baseline import _dump
from backend.services.artifact_identity import sha256_utf8_lf

EVALS = Path(__file__).resolve().parent
DEPTH = 50


def classify(rank: int | None) -> str:
    if rank is not None and rank <= 10:
        return "top10"
    if rank is not None and rank <= DEPTH:
        return "rerankable"
    return "missing"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = EVALS / argv[0]
    sha = sha256_utf8_lf(path)
    frozen = json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") == sha
    if not frozen:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1

    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    chunks = load_chunks()
    doc_of = {c["chunk_id"]: c["source_path"] for c in chunks}
    bm25, dense = BM25(chunks), Dense(chunks)
    per_q = []
    for r in rows:
        if r["kind"] != "relevant":
            continue
        ranked = {"bm25": [c for c, _ in bm25.search(r["input"], DEPTH)],
                  "dense": [c for c, _ in dense.search(r["input"], DEPTH)]}
        ranked["rrf"] = rrf([ranked["bm25"], ranked["dense"]], DEPTH)
        gold = r["gold_chunks"]
        ranks = {m: {g: (lst.index(g) + 1 if g in lst else None) for g in gold} for m, lst in ranked.items()}
        best = {m: min((v for v in rk.values() if v), default=None) for m, rk in ranks.items()}
        per_q.append({
            "id": r["id"], "input": r["input"], "gold": gold,
            "gold_docs": sorted({doc_of[g] for g in gold}),
            "gold_ranks": ranks, "best_rank": best,
            "class": {m: classify(v) for m, v in best.items()},
            "rrf_top3_docs": [doc_of[c] for c in ranked["rrf"][:3]],
        })

    counts = {m: {k: sum(q["class"][m] == k for q in per_q) for k in ("top10", "rerankable", "missing")}
              for m in ("bm25", "dense", "rrf")}
    kst = timezone(timedelta(hours=9))
    result = {"measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"), "dataset": path.name,
              "dataset_sha256": sha, "depth": DEPTH, "counts_relevant_15": counts, "per_question": per_q}
    out = EVALS / "results" / f"diagnose_{path.stem}.json"
    out.write_text(_dump(result), encoding="utf-8")

    print(f"{'#':>3} " + " ".join(f"{m:>6}" for m in ("bm25", "dense", "rrf")) + "  분류(rrf)")
    for q in per_q:
        print(f"{q['id']:>3} " + " ".join(f"{str(q['best_rank'][m] or '-'):>6}" for m in ("bm25", "dense", "rrf"))
              + f"  {q['class']['rrf']}")
    for m, c in counts.items():
        print(m, c)
    print("저장:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
