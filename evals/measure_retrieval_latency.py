"""LAT-01: 서비스 검색기(hybrid_retrieve)의 단계별 지연과 비용을 동결 v2로 잰다.

검색 코드는 바꾸지 않고, 단계 함수만 시간을 재는 래퍼로 감싼다.
결과 파일에는 질문 본문을 넣지 않는다(문항 id·단계 시간·비용·상위 5개 청크 id만).

    DEMO_MODE=0 LANGFUSE_ENABLED=0 DENSE_VECTOR_DIR=<voyage-4 벡터 폴더> \
        python evals/measure_retrieval_latency.py   # 키는 저장소 루트의 환경 파일에서 읽는다
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATASET = ROOT / "evals" / "dataset_v2.jsonl"
FROZEN = ROOT / "evals" / "FROZEN.json"
STAGES = ("bm25_s", "embed_s", "dense_rank_s", "rerank_s", "rerank_first_s", "rerank_reorder_s", "total_s")


def percentile(values: list[float], q: float) -> float:
    """선형 보간 백분위수 (numpy 기본값과 같은 방식)."""
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def summarize(rows: list[dict]) -> dict:
    out = {"n": len(rows)}
    for stage in STAGES:
        values = [row[stage] for row in rows]
        out[stage] = {
            "p50": percentile(values, 0.5), "p95": percentile(values, 0.95),
            "mean": statistics.fmean(values), "max": max(values),
        }
    costs = [row["cost_usd"] for row in rows if row["cost_usd"] is not None]
    out["cost_usd_total"] = sum(costs)
    out["cost_usd_per_query"] = sum(costs) / len(costs) if costs else None
    out["cost_missing"] = len(rows) - len(costs)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "evals" / "results" / "lat01_retrieval_latency_v2.json")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    if args.env_file and args.env_file.is_file():
        from dotenv import load_dotenv

        load_dotenv(args.env_file, override=False)  # 이미 설정한 DEMO_MODE·LANGFUSE_ENABLED 등은 유지
    if os.getenv("DEMO_MODE", "1") != "0":
        print("DEMO_MODE=0 이 필요합니다", file=sys.stderr)
        return 2

    from backend.rag import hybrid
    from backend.rag.bm25 import BM25
    from backend.services import llm
    from backend.services.artifact_identity import sha256_utf8_lf
    from evals.metrics import recall_at_k

    dataset_sha = sha256_utf8_lf(DATASET)
    if json.loads(FROZEN.read_text(encoding="utf-8"))[DATASET.name]["sha256"] != dataset_sha:
        raise SystemExit("FROZEN_DATASET_HASH_MISMATCH")

    timer: dict = {}

    def timed(name, fn):
        def wrapper(*a, **kw):
            start = time.perf_counter()
            try:
                return fn(*a, **kw)
            finally:
                timer[name] = timer.get(name, 0.0) + time.perf_counter() - start
        return wrapper

    costs: list = []

    def track_cost(fn):
        def wrapper(*a, **kw):
            out = fn(*a, **kw)
            costs.append(out.get("cost_usd"))
            return out
        return wrapper

    BM25.search = timed("bm25_s", BM25.search)
    llm.embed = timed("embed_s", track_cost(llm.embed))
    base_rerank = timed("rerank_s", track_cost(llm.rerank))

    def rerank_by_model(query, documents, *, model, **kw):  # 2단계 재정렬(#389)을 단계별로 나눠 잰다
        name = "rerank_reorder_s" if model == getattr(hybrid, "COHERE_REORDER_MODEL", None) else "rerank_first_s"
        return timed(name, base_rerank)(query, documents, model=model, **kw)

    llm.rerank = rerank_by_model
    hybrid.dense_ranked = timed("dense_total_s", hybrid.dense_ranked)

    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    results = []
    for row in rows:
        timer.clear()
        costs.clear()
        start = time.perf_counter()
        hits = hybrid.hybrid_retrieve(row["input"], question=row["input"], k=5)
        total = time.perf_counter() - start
        ranked = [hit["chunk_id"] for hit in hits]
        known = [c for c in costs if c is not None]
        result = {
            "id": row["id"], "kind": row["kind"],
            "method": hits[0]["retrieval_method"] if hits else None,
            "degraded": hits.degraded,
            "bm25_s": timer.get("bm25_s", 0.0),
            "embed_s": timer.get("embed_s", 0.0),
            "dense_rank_s": max(timer.get("dense_total_s", 0.0) - timer.get("embed_s", 0.0), 0.0),
            "rerank_s": timer.get("rerank_s", 0.0),
            "rerank_first_s": timer.get("rerank_first_s", 0.0),
            "rerank_reorder_s": timer.get("rerank_reorder_s", 0.0),
            "total_s": total,
            "provider_calls": len(costs),
            "cost_usd": sum(known) if len(known) == len(costs) else None,
            "top5": ranked,
        }
        if row["kind"] == "relevant" and row.get("gold_chunks"):
            result["recall_at_5"] = recall_at_k(ranked, set(row["gold_chunks"]), 5)
        results.append(result)
        print(f"Q{row['id']:03d} {result['method']} total={total:.2f}s rerank={result['rerank_s']:.2f}s "
              f"cost={result['cost_usd']}", flush=True)

    relevant = [r for r in results if "recall_at_5" in r]
    report = {
        "experiment": "LAT-01",
        "measured_at_kst": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
        "code": os.getenv("LAT_CODE_LABEL", "PR #325 d100467 (backend.rag.hybrid.hybrid_retrieve)"),
        "dataset": DATASET.name, "dataset_sha256": dataset_sha,
        "models": {"embed": hybrid.EMBED_MODEL, "rerank": hybrid.COHERE_RERANK_MODEL,
                   "reorder": getattr(hybrid, "COHERE_REORDER_MODEL", None)},
        "summary_all": summarize(results),
        "summary_excluding_first": summarize(results[1:]) if len(results) > 1 else None,
        "degraded_counts": {
            str(key): sum(1 for r in results if r["degraded"] == key)
            for key in {r["degraded"] for r in results}
        },
        "recall_at_5_relevant_mean": (
            statistics.fmean(r["recall_at_5"] for r in relevant) if relevant else None
        ),
        "per_case": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("summary_all", "degraded_counts", "recall_at_5_relevant_mean")},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
