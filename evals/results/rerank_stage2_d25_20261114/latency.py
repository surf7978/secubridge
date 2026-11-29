"""재정렬 호출 지연 측정(조 키). 1단계 = 서비스 후보 전체에 rerank-4-pro, 2단계 = 그 상위 5에 rerank-5-fast.
사용: python3 -I latency.py <회수>   결과: results/latency.json"""
import json, sys, time, statistics as st
from pathlib import Path
HERE = Path(__file__).resolve().parent; PROJ = HERE.parent
sys.path.insert(0, str(PROJ / "D21_청킹v3/measure"))
import common  # noqa: E402
from backend.rag import hybrid  # noqa: E402
from backend.services import llm  # noqa: E402
SPENT = HERE / "results/spent.json"; BUDGET = 0.1
by = {json.loads(l)["chunk_id"]: json.loads(l) for l in open(common.ROOT / "data/chunks.jsonl")}
cases = {json.loads(l)["id"]: json.loads(l) for l in open(common.ROOT / "evals/dataset_v3.jsonl")}
rows = json.load(open(PROJ / "D16_중복제거/results/pool_v3_E0_r1.json"))["rows"]
def order(row):
    p = row["pool"]; return [p[i] for i in sorted(range(len(p)), key=lambda i: (-row["scores"][i], i))]
t1, t2, cost = [], [], 0.0
spent0 = json.loads(SPENT.read_text())["usd"]
try:
    for rep in range(int(sys.argv[1])):
        for row in rows:
            if spent0 + cost > BUDGET: raise RuntimeError("비용 상한 초과")
            q = cases[row["id"]]["input"]; docs = [hybrid.rerank_document(by[c]) for c in row["pool"]]
            s = time.perf_counter(); o = llm.rerank(q, docs, model=hybrid.COHERE_RERANK_MODEL); t1.append(time.perf_counter() - s); cost += float(o["cost_usd"] or 0)
            top = order(row)[:5]
            s = time.perf_counter(); o = llm.rerank(q, [hybrid.rerank_document(by[c]) for c in top], model="cohere/rerank-5-fast"); t2.append(time.perf_counter() - s); cost += float(o["cost_usd"] or 0)
finally:
    d = json.loads(SPENT.read_text()); d["usd"] += cost; d["log"].append({"note": "지연 측정", "usd": cost}); SPENT.write_text(json.dumps(d, ensure_ascii=False))
q = lambda xs: {"n": len(xs), "median": round(st.median(xs), 3), "p90": round(sorted(xs)[int(len(xs) * 0.9) - 1], 3), "max": round(max(xs), 3)}
res = {"model_stage1": hybrid.COHERE_RERANK_MODEL, "stage1_s": q(t1), "stage2_5fast_s": q(t2), "cost_usd": round(cost, 4), "measured_at_kst": time.strftime("%Y-%m-%d %H:%M:%S")}
(HERE / "results/latency.json").write_text(json.dumps(res, ensure_ascii=False, indent=1)); print(json.dumps(res, ensure_ascii=False))
