"""D3 실험 3(사전 등록 #4): 베이스라인 RRF 융합 후보 전체를 API LLM 채점으로 다시 정렬한다.

    DEMO_MODE=0 python evals/run_rerank_llm.py dataset_v1.jsonl

후보: BM25·dense 각 10개를 RRF(K=60)로 합친 전체(질문당 최대 20개) — 베이스라인과 같은 후보.
재정렬: 질문·조각 한 쌍마다 backend/services/llm.py로 0~10 정수를 받는다(1주 12강의 LLM cross-encoder 원리).
키는 저장소 루트 .env의 OPENROUTER_API_KEY를 실행 중에만 읽는다. 응답은 입력 해시로 캐시해
다시 돌리면 호출하지 않는다. 호출 수와 비용에 상한을 둔다.
"""
import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
load_dotenv(ROOT / ".env", override=False)  # 명령줄의 DEMO_MODE=0이 .env 값보다 우선

from metrics import mrr, ndcg_at_k, recall_at_k  # noqa: E402
from retrievers import BM25, Dense, load_chunks, rrf  # noqa: E402
from run_baseline import KS, _dump, validate  # noqa: E402

from backend.rag.hybrid import RERANK_MODEL, rerank_messages  # noqa: E402
from backend.services import llm  # noqa: E402
from backend.services.artifact_identity import sha256_utf8_lf  # noqa: E402

MODEL = RERANK_MODEL
PRICE_IN, PRICE_OUT = 0.15e-6, 0.60e-6  # OpenRouter 조회 단가(USD/토큰). 보고 비용이 없을 때만 쓴다
MAX_CALLS = 600
BUDGET_USD = 0.50
WORKERS = 8


class Scorer:
    def __init__(self, cache_path: Path):
        self.path, self.lock = cache_path, threading.Lock()
        self.cache = {}
        if cache_path.exists():
            for line in cache_path.open(encoding="utf-8"):
                obj = json.loads(line)  # 한 줄에 항목 하나(dict) 또는 여러 개(list)
                for row in obj if isinstance(obj, list) else [obj]:
                    self.cache[row["key"]] = row
        self.calls, self.spent, self.parse_fail = 0, 0.0, 0

    def compact(self, per_line: int = 25) -> None:
        """실행 중 한 줄씩 덧붙인 캐시를 키 순서로 per_line개씩 묶어 다시 쓴다(PR diff 분량 축소, 값은 동일)."""
        rows = [self.cache[k] for k in sorted(self.cache)]
        self.path.write_text("".join(json.dumps(rows[i:i + per_line], ensure_ascii=False) + "\n"
                                     for i in range(0, len(rows), per_line)), encoding="utf-8")

    def score(self, question: str, text: str) -> dict:
        messages = rerank_messages(question, text)
        key = hashlib.sha256(json.dumps([MODEL, messages], ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            if key in self.cache:
                return {**self.cache[key], "cached": True}
            if self.calls >= MAX_CALLS or self.spent >= BUDGET_USD:
                raise RuntimeError(f"상한 도달: 호출 {self.calls}, 비용 ${self.spent:.4f}")
            self.calls += 1
        out = llm.complete(messages, model=MODEL, max_tokens=4, temperature=0.0,
                           phase="retrieval_baseline")
        cost = out["cost_usd"]
        if cost is None:
            cost = (out["prompt_tokens"] or 0) * PRICE_IN + (out["completion_tokens"] or 0) * PRICE_OUT
        m = re.search(r"\d+", out["text"])
        row = {"key": key, "score": min(int(m.group()), 10) if m else 0, "raw": out["text"], "parsed": bool(m),
               "model": out["model"], "prompt_tokens": out["prompt_tokens"],
               "completion_tokens": out["completion_tokens"], "cost_usd": cost, "latency_s": out["latency_s"]}
        with self.lock:
            self.spent += cost
            self.parse_fail += not m
            self.cache[key] = row
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {**row, "cached": False}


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
    text = {c["chunk_id"]: c["text"] for c in chunks}
    bm25, dense = BM25(chunks), Dense(chunks)
    base = {q["id"]: q for q in json.loads((EVALS / "results" / f"baseline_{path.stem}.json").read_text())["per_question"]}

    pools = {}
    for r in rows:
        pool = rrf([[c for c, _ in bm25.search(r["input"], 10)], [c for c, _ in dense.search(r["input"], 10)]], 20)
        if r["kind"] == "relevant" and pool[:10] != base[r["id"]]["ranked"]["rrf"]:
            raise RuntimeError(f"#{r['id']}: 후보 앞 10개가 베이스라인 RRF와 다릅니다")
        pools[r["id"]] = pool

    scorer = Scorer(EVALS / "results" / f"rerank_llm_cache_{path.stem}.jsonl")
    jobs = [(r["id"], c, r["input"]) for r in rows for c in pools[r["id"]]]
    t0 = time.perf_counter()
    with ThreadPoolExecutor(WORKERS) as ex:
        scored = list(ex.map(lambda j: (j[0], j[1], scorer.score(j[2], text[j[1]])), jobs))
    wall = time.perf_counter() - t0
    if scorer.calls:
        scorer.compact()
    got = {(qid, c): s for qid, c, s in scored}

    per_q, irr, lat = [], [], []
    for r in rows:
        pool = pools[r["id"]]
        sc = [got[(r["id"], c)] for c in pool]
        fresh = [s["latency_s"] for s in sc if not s["cached"]]
        lat += fresh
        order = sorted(range(len(pool)), key=lambda i: (-sc[i]["score"], i))  # 동점이면 RRF 순서
        ranked = [pool[i] for i in order[:10]]
        top1 = sc[order[0]]["score"]
        if r["kind"] == "irrelevant":
            irr.append({"id": r["id"], "type": r["irrelevant_type"], "top1_llm": top1})
            continue
        gold = set(r["gold_chunks"])
        m = {**{f"recall@{k}": recall_at_k(ranked, gold, k) for k in KS}, "mrr": mrr(ranked, gold),
             "ndcg@10": ndcg_at_k(ranked, gold, 10)}
        per_q.append({"id": r["id"], "gold": sorted(gold), "ranked": ranked, "pool_size": len(pool),
                      "scores": {pool[i]: sc[i]["score"] for i in range(len(pool))}, "top1_llm": top1,
                      "metrics": m, "baseline_rrf": base[r["id"]]["metrics"]["rrf"]})
    keys = per_q[0]["metrics"]
    summary = {"rerank_llm": {k: sum(q["metrics"][k] for q in per_q) / len(per_q) for k in keys},
               "baseline_rrf": {k: sum(q["baseline_rrf"][k] for q in per_q) / len(per_q) for k in keys}}
    diff = {m: {"better": [q["id"] for q in per_q if q["metrics"][m] > q["baseline_rrf"][m] + 1e-9],
                "worse": [q["id"] for q in per_q if q["metrics"][m] < q["baseline_rrf"][m] - 1e-9]}
            for m in ("mrr", "recall@5", "recall@10")}
    all_sc = [s for _, _, s in scored]
    lat.sort()
    usage = {"pairs": len(jobs), "api_calls_this_run": scorer.calls, "cached_hits": sum(s["cached"] for s in all_sc),
             "cost_usd_this_run": scorer.spent, "cost_usd_all_pairs": sum(s["cost_usd"] for s in all_sc),
             "prompt_tokens_all_pairs": sum(s["prompt_tokens"] or 0 for s in all_sc),
             "parse_fail": sum(not s["parsed"] for s in all_sc), "wall_seconds_this_run": wall, "workers": WORKERS,
             "call_latency_s": {"p50": lat[len(lat) // 2], "p95": lat[int(len(lat) * 0.95) - 1], "max": lat[-1]} if lat else None,
             "score_hist": {str(v): sum(s["score"] == v for s in all_sc) for v in range(11)}}

    kst = timezone(timedelta(hours=9))
    result = {
        "measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"),
        "dataset": path.name, "dataset_sha256": sha, "frozen": True, "unique_chunks": len(chunks),
        "config": {"candidates": "baseline RRF K=60 of bm25@10 + dense@10, all fused (<=20)",
                   "reranker": f"{MODEL} via OpenRouter, pointwise 0-10, temperature 0, max_tokens 4",
                   "tie": "RRF order", "retrieved": 10, "unit": "chunk_id"},
        "summary_relevant_15": summary, "changed": diff, "usage": usage,
        "per_question": per_q, "irrelevant_top1_scores": irr,
    }
    out = EVALS / "results" / f"rerank_llm_{path.stem}.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'방식':13s}" + "".join(f"{k:>11s}" for k in keys))
    for name, s in summary.items():
        print(f"{name:13s}" + "".join(f"{v:11.3f}" for v in s.values()))
    for m, d in diff.items():
        print(f"{m} 좋아짐 {d['better']} 나빠짐 {d['worse']}")
    print(json.dumps({k: v for k, v in usage.items()}, ensure_ascii=False))
    print("저장:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
