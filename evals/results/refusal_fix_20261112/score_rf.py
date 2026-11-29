"""RF-01~04 채점: SM-V2 규칙(v2 정확 일치) + v3 묶음 일치. 외부 호출 없음."""
import json, statistics, sys
from collections import Counter
from pathlib import Path
# 사용: 측정 작업 폴더(조건별 clean checkout base/…, runner/results/rf_*.jsonl)에 복사해 실행한다.
# 원시 결과는 raw/에 보관(같은 파일명).
RF = Path(__file__).resolve().parent
EV = RF / "base/evals"
v2 = {json.loads(l)["id"]: json.loads(l) for l in open(EV / "dataset_v2.jsonl", encoding="utf-8")}
v3 = {json.loads(l)["id"]: json.loads(l) for l in open(EV / "dataset_v3.jsonl", encoding="utf-8")}
def gold3(row):
    ids = set(row.get("gold_chunks") or [])
    for g in row.get("gold_groups") or []:
        ids.add(g["canonical"]); ids |= {e["chunk_id"] for e in g.get("equivalents", []) if e.get("status") == "accepted"}
    return ids
def label(c, ver):
    row = v2[c["id"]]
    ans = c.get("final_status") == "pending_approval" and not c.get("error_type")
    if c.get("error_type"): return "오류"
    if row["kind"] == "relevant":
        if not ans: return "과잉 거절"
        gold = set(row.get("gold_chunks") or []) if ver == "v2" else gold3(v3[c["id"]])
        return "정답 근거" if gold & set(c.get("citation_ids") or []) else "오답 근거"
    return "환각 위험" if ans else "올바른 거절"
KEYS = ["정답 근거", "오답 근거", "과잉 거절", "올바른 거절", "환각 위험", "오류"]
out = {}
for cond in ["base", "rf04", "rf03", "rf01", "rf02"]:
    runs = []
    for r in (1, 2, 3):
        recs = [json.loads(l) for l in open(RF / f"runner/results/rf_{cond}_r{r}.jsonl", encoding="utf-8")]
        cases = [x for x in recs if x.get("record_type") == "case_result"]
        summ = next(x for x in recs if x.get("record_type") == "run_summary")
        cnt2 = Counter(label(c, "v2") for c in cases); cnt3 = Counter(label(c, "v3") for c in cases)
        fix = Counter(label(c, "v2") for c in cases if c["task"] == "fix_plan")
        fails = Counter(c.get("failure_reason") for c in cases if c.get("final_status") != "pending_approval")
        runs.append({"v2": cnt2, "v3": cnt3, "fix": fix, "fails": fails, "cost": summ["provider_cost_usd"],
                     "calls": summ["provider_attempts"], "errors": summ["error_cases"], "n": len(cases),
                     "per": {c["id"]: label(c, "v2") for c in cases}})
    out[cond] = runs
def med(cond, key, sub): return statistics.median(r[sub][key] for r in out[cond])
def vals(cond, key, sub): return ",".join(str(r[sub][key]) for r in out[cond])
print("| 지표 | " + " | ".join(out) + " |"); print("|---" * (len(out) + 1) + "|")
for sub, keys in (("v2", KEYS[:5]), ("v3", ["정답 근거", "오답 근거"]), ("fix", ["정답 근거", "과잉 거절"])):
    for k in keys:
        print(f"| {sub} {k} | " + " | ".join(f"{vals(c,k,sub)} → **{med(c,k,sub):g}**" for c in out) + " |")
print("| 비용(50문항) | " + " | ".join(",".join(f"{r['cost']:.3f}" for r in out[c]) for c in out) + " |")
print("| 호출 수 | " + " | ".join(",".join(str(r['calls']) for r in out[c]) for c in out) + " |")
print("| 오류·완료 | " + " | ".join(",".join(f"{r['errors']}/{r['n']}" for r in out[c]) for c in out) + " |")
print("총비용", round(sum(r["cost"] for c in out for r in out[c]), 4))
for c in out:
    tot = Counter()
    for r in out[c]: tot.update(r["fails"])
    print(c, "거절 사유(3회 합):", dict(tot.most_common(6)))
with open(RF / "score_rf.jsonl", "w", encoding="utf-8") as f:
    for c in out:
        for i, r in enumerate(out[c], 1):
            f.write(json.dumps({"condition": c, "run": i, "v2": dict(r["v2"]), "v3": dict(r["v3"]), "fix": dict(r["fix"]),
                                "fails": dict(r["fails"]), "cost": r["cost"], "calls": r["calls"], "per": r["per"]},
                               ensure_ascii=False) + "\n")
