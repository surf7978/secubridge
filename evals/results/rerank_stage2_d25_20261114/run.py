"""D25 실행. python3 -I run.py pool <A|B|C> <run>  |  python3 -I run.py score"""
import collections, json, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent; PROJ = HERE.parent
sys.path.insert(0, str(PROJ / "D21_청킹v3/measure"))
import common  # noqa: E402  조 키(값 출력 안 함)·서비스 경로
BUDGET = 0.1; SPENT = HERE / "results/spent.json"; MODEL = "cohere/rerank-5-fast"
def spent(): return json.loads(SPENT.read_text())["usd"] if SPENT.exists() else 0.0
def order(row):
    p = row["pool"]; return [p[i] for i in sorted(range(len(p)), key=lambda i: (-row["scores"][i], i))]
def stage1(cfg, r):
    if cfg == "A": return {x["id"]: order(x)[:5] for x in json.load(open(PROJ / f"D16_중복제거/results/pool_v3_E0_r{r}.json"))["rows"]}
    if cfg == "B": return {x["id"]: order(x)[:5] for x in json.load(open(PROJ / f"D21_청킹v3/measure/results/pool_c30_r{r}.json"))["rows"]}
    return {x["id"]: x["top5"][:5] for x in json.load(open(PROJ / f"D20_질의확장/results/v3_E0-MQ_r{r}.json"))["rows"]}
if sys.argv[1] == "pool":
    from backend.rag import hybrid
    from backend.services import llm
    CFG, RUN = sys.argv[2], int(sys.argv[3])
    by = {json.loads(l)["chunk_id"]: json.loads(l) for l in open(common.ROOT / "data/chunks.jsonl")}
    cases = {json.loads(l)["id"]: json.loads(l) for l in open(common.ROOT / "evals/dataset_v3.jsonl")}
    S1 = stage1(CFG, RUN); stats, rows = collections.Counter(), []
    try:
        for q, top in S1.items():
            if spent() + stats["cost"] > BUDGET: raise RuntimeError("비용 상한 초과")
            try:
                o = llm.rerank(cases[q]["input"], [hybrid.rerank_document(by[c]) for c in top], model=MODEL)
                stats["cost"] += float(o["cost_usd"] or 0); sc, failed = [float(x) for x in o["scores"]], False
            except Exception as e:  # noqa: BLE001
                sc, failed = None, True; stats["fail:" + type(e).__name__] += 1
            rows.append({"id": q, "stage1": top, "scores": sc, "failed": failed})
    finally:
        d = json.loads(SPENT.read_text()) if SPENT.exists() else {"usd": 0.0, "log": []}
        d["usd"] += stats["cost"]; d["log"].append({"note": f"{MODEL} {CFG} r{RUN}", "usd": stats["cost"]}); SPENT.write_text(json.dumps(d, ensure_ascii=False))
    (HERE / f"results/top5_{CFG}_r{RUN}.json").write_text(json.dumps({"cfg": CFG, "run": RUN, "model": MODEL, "measured_at_kst": time.strftime("%Y-%m-%d %H:%M:%S"), "stats": dict(stats), "rows": rows}, ensure_ascii=False))
    print(CFG, f"r{RUN}", dict(stats), f"누적 ${spent():.4f}"); sys.exit()
# score
import math
EV = PROJ / "evals"
r3 = {(v[1], v[0]): v[2] for v in json.load(open(EV / "v3_judgments_r3.json"))["items"].values()}
lab = {}
for kf, jf in (("v3_judging_key.json", "v3_judgments_r1.json"), ("v3_rejudge_r2_key.json", "v3_judgments_r2.json")):
    key = json.load(open(EV / kf))["items"]; jd = json.load(open(EV / jf))["items"]; sh = {v["sheet_no"]: k for k, v in key.items()}
    for s, v in jd.items():
        if s in sh: q, c = sh[s].split(":", 1); lab[(int(q), c)] = v[2]
G = {}
for l in open(EV / "dataset_v3.judged_r2.jsonl"):
    r = json.loads(l)
    if r["kind"] == "relevant": G[r["id"]] = [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"] if e.get("status") == "accepted"} for g in r["gold_groups"]]
v2 = {json.loads(l)["id"]: set(json.loads(l)["gold_chunks"]) for l in open(common.ROOT / "evals/dataset_v2.jsonl")}
def gain(q, c):
    if any(c in g for g in G[q]): return 1.0
    if (q, c) in r3: return {"충분": 1.0, "부분": 0.5, "무관": 0.0}[r3[(q, c)]]
    return 0.5 if lab.get((q, c)) == "부분" else 0.0
def ideal(q):
    gs = [1.0] * sum(len(g) for g in G[q]) + [gain(q, c) for (qq, c) in set(lab) | set(r3) if qq == q and not any(c in g for g in G[q])]
    return sum(x / math.log2(i + 2) for i, x in enumerate(sorted(gs, reverse=True)[:5]))
def met(rows):
    a = collections.defaultdict(float)
    for q, rk in rows:
        m = set().union(*G[q])
        a["R@5"] += sum(bool(set(rk[:5]) & g) for g in G[q]) / len(G[q]) / 25
        a["MRR(r2)"] += next((1 / i for i, c in enumerate(rk, 1) if c in m), 0) / 25
        a["MRR(r3)"] += next((1 / i for i, c in enumerate(rk, 1) if c in m or r3.get((q, c)) == "충분"), 0) / 25
        a["v2 R@5"] += len(set(rk[:5]) & v2[q]) / len(v2[q]) / 25
        a["nDCG@5"] += sum(gain(q, c) / math.log2(i + 2) for i, c in enumerate(rk[:5])) / ideal(q) / 25
        a["r3미판정"] += sum(1 for c in rk[:5] if c not in m and (q, c) not in r3)
    return a
print(f"{'구성':14s} {'회차':>4s} " + " ".join(f"{k:>8s}" for k in ("R@5", "MRR(r2)", "MRR(r3)", "v2 R@5", "nDCG@5", "r3미판정")))
summ = {}
for cfg in ("A", "B", "C"):
    for mode in ("1단계만", "2단계"):
        acc = collections.defaultdict(float)
        for r in (1, 2):
            if mode == "1단계만":
                rows = list(stage1(cfg, r).items())
            else:
                R = json.load(open(HERE / f"results/top5_{cfg}_r{r}.json"))["rows"]
                rows = [(x["id"], x["stage1"] if x["scores"] is None else [x["stage1"][i] for i in sorted(range(5), key=lambda i: (-x["scores"][i], i))]) for x in R]
            m = met(rows); name = f"{cfg} {mode}"
            print(f"{name:14s} {'r' + str(r):>4s} " + " ".join(f"{m[k]:8.3f}" for k in ("R@5", "MRR(r2)", "MRR(r3)", "v2 R@5", "nDCG@5")) + f" {m['r3미판정']:8.0f}")
            for k, v in m.items(): acc[k] += v / 2
        summ[f"{cfg} {mode}"] = dict(acc)
print("\n2회 평균:")
for k, v in summ.items(): print(f"  {k:14s} " + " ".join(f"{x}={v[x]:.3f}" for x in ("R@5", "MRR(r2)", "MRR(r3)", "v2 R@5", "nDCG@5")) + f" 미판정={v['r3미판정']:.1f}")
(HERE / "results/score.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1))
