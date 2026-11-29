"""생성 평가셋 gen1 그래프 결과 채점·판정(사전 등록: d29_일반화_gen1_사전등록_20261110.md). API 호출 없음.

    python3 -I score_gen1.py
"""
import glob, json, statistics as st
from pathlib import Path

HOME = Path(__file__).resolve().parent
DS = {r["id"]: r for r in map(json.loads, open(HOME / "gen_set" / "dataset_gen1.jsonl", encoding="utf-8"))}
SETS = {"g1_d25a": "results_graph/g1_d25a_2026*_r[0-9].jsonl", "g1_d29": "results_graph/g1_d29_2026*_r[0-9].jsonl"}


def score(path):
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    rs = rows[1:]
    assert len(rs) == 50, (path, len(rs))
    m = dict.fromkeys(("gold", "accept", "hit5", "over", "risk", "err", "notrun"), 0)
    per = {}
    for c in rs:
        i, r = c["id"], DS[c["id"]]
        cit, hits = set(c.get("citation_ids") or []), set(c.get("x_hit_ids") or [])
        m["err"] += bool(c.get("error_type")); m["notrun"] += c.get("error_type") == "NOT_RUN_COST_CAP"
        if r["kind"] == "relevant":
            eg = r.get("evidence_groups") or []
            ok_set = set(r["gold_chunks"]) | {x for e in eg for x in e["any_of"]}
            g = bool(cit & set(r["gold_chunks"]))
            acc = g or (bool(eg) and all(cit & set(e["any_of"]) for e in eg))
            m["gold"] += g; m["accept"] += acc; m["hit5"] += bool(hits & ok_set)
            m["over"] += c["final_status"] == "no_result"
            per[i] = [g, acc, c["final_status"], c.get("failure_reason"), c.get("error_type")]
        else:
            m["risk"] += c["final_status"] == "pending_approval"
            per[i] = [None, None, c["final_status"], c.get("failure_reason"), c.get("error_type")]
    return m, per


def main():
    out = {}
    for name, pat in SETS.items():
        files = sorted(glob.glob(str(HOME / pat)))
        runs = [score(f) for f in files]
        out[name] = {"files": [Path(f).name for f in files], "m": [r[0] for r in runs], "per": [r[1] for r in runs]}
        print(name, len(files), "회")
        for k in runs[0][0]:
            v = [r[0][k] for r in runs]
            print(f"  {k}: {v} 중앙 {st.median(v)} 합 {sum(v)}")
    a, b = out["g1_d25a"], out["g1_d29"]
    med = lambda s, k: st.median([m[k] for m in s["m"]])  # noqa: E731
    acc_a, acc_b = med(a, "accept"), med(b, "accept")
    risk_b = sum(m["risk"] for m in b["m"]); err_b = max(m["err"] for m in b["m"])
    over_a, over_b = sum(m["over"] for m in a["m"]), sum(m["over"] for m in b["m"])
    if err_b >= 3 or any(m["notrun"] for m in b["m"]):
        v = "무효"
    elif acc_b <= acc_a - 2 or risk_b >= 1:
        v = "일반화 실패"
    elif acc_b >= acc_a and risk_b == 0 and err_b <= 1 and over_b <= over_a + 2:
        v = "일반화 확인"
    else:
        v = "판단 보류"
    print(f"판정: {v} (근거 인정 중앙 {acc_a}→{acc_b}, 답변 위험 {risk_b}, 회당 최대 오류 {err_b}, 과잉 거절 합 {over_a}→{over_b})")
    print("--- 관련 문항 근거 인정 (g1_d25a → g1_d29), 다른 문항만")
    for i in sorted(k for k in DS if DS[k]["kind"] == "relevant"):
        x = sum(bool(p[i][1]) for p in a["per"]); y = sum(bool(p[i][1]) for p in b["per"])
        if x / len(a["per"]) != y / len(b["per"]):
            print(f"  #{i}: {x}/{len(a['per'])} → {y}/{len(b['per'])}  d29 상태 {[p[i][2][:7] + ('/' + str(p[i][3]) if p[i][3] else '') for p in b['per']]}")
    for n, s in out.items():
        print(n, "답변 위험", sorted({i for p in s["per"] for i, v in p.items() if v[0] is None and v[2] == "pending_approval"}),
              "오류", sorted({(i, v[4]) for p in s["per"] for i, v in p.items() if v[4]}))
    out["verdict"] = v
    for n in ("g1_d25a", "g1_d29"):
        out[n]["per"] = [{str(i): v for i, v in p.items()} for p in out[n]["per"]]
    (HOME / "results_graph" / "g1_d29_vs_d25a_score.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
