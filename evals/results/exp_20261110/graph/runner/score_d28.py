"""d25a 대 d28(Cohere 문서명·섹션 입력) 그래프 50×3 채점. API 호출 없음.
사전 등록: Cohere_문서명입력_그래프측정_사전등록_20261110.md

    python3 -I score_d28.py
"""
import glob, json, statistics as st, sys
from pathlib import Path

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME.parent))
from metrics_groups import group_recall_at_k  # noqa: E402

V2 = {r["id"]: r for r in map(json.loads, open("/Users/kkwakbab/Sync/Kwak/proj3-snap-8051691/evals/dataset_v2.jsonl", encoding="utf-8"))}
V3 = {r["id"]: r for r in map(json.loads, open(HOME.parent / "dataset_v3.judged_r1.jsonl", encoding="utf-8")) if r["kind"] == "relevant"}
SETS = {"d25a": "results_graph/d25a_prune50_*_r[0-9].jsonl", "d28": "results_graph/d28_ctx50_*_r[0-9].jsonl"}


def groups(i):
    return [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"]} for g in V3[i]["gold_groups"]]


def score(path):
    rows = [json.loads(l) for l in open(HOME / path, encoding="utf-8")]
    meta, rs = rows[0], rows[1:]
    assert len(rs) == 50 and meta["dataset_sha256"].startswith("d7f889cc"), (path, len(rs))
    m = {k: 0 for k in ("gold", "accept", "group_cite", "over", "risk", "err", "notrun")}
    r5, cost, per = [], 0.0, {}
    for c in rs:
        i, cit = c["id"], set(c.get("citation_ids") or [])
        rel = V2[i]["kind"] == "relevant"
        cost += sum(r.get("cost_usd") or 0 for r in (c.get("usage") or {}).get("requests", [])) + (c.get("x_rerank_cost") or 0)
        m["err"] += bool(c.get("error_type"))
        m["notrun"] += c.get("error_type") == "NOT_RUN_COST_CAP"
        if rel:
            g = bool(cit & set(V2[i]["gold_chunks"]))
            eg = V2[i].get("evidence_groups") or []
            acc = g or (bool(eg) and all(cit & set(e["any_of"]) for e in eg))
            gc = any(cit & s for s in groups(i))
            m["gold"] += g; m["accept"] += acc; m["group_cite"] += gc
            m["over"] += c["final_status"] == "no_result"
            r5.append(group_recall_at_k(c.get("x_hit_ids") or [], groups(i), 5))
            per[i] = (g, gc, c["final_status"])
        else:
            m["risk"] += c["final_status"] == "pending_approval"
            per[i] = (None, None, c["final_status"])
    m["hit_group_r5"] = round(sum(r5) / len(r5), 3)
    m["cost"] = round(cost, 4)
    return meta, m, per


def main():
    out = {}
    for name, pat in SETS.items():
        files = sorted(glob.glob(str(HOME / pat)))
        assert len(files) == 3, (name, files)
        runs = [score(Path(f).relative_to(HOME)) for f in files]
        flags = runs[0][0].get("flags")
        summ = {}
        for k in runs[0][1]:
            v = [r[1][k] for r in runs]
            summ[k] = {"runs": v, "median": st.median(v), "sum": round(sum(v), 4)}
        out[name] = {"files": [Path(f).name for f in files], "flags": flags, "summary": summ, "per": [r[2] for r in runs]}
        print(name, flags)
        for k, v in summ.items():
            print(f"  {k}: {v['runs']} 중앙 {v['median']} 합 {v['sum']}")
    print("--- 관련 문항별 정답 근거 3회 합 (d25a → d28), 다른 문항만")
    for i in sorted(V3):
        a = sum(p[i][0] for p in out["d25a"]["per"]); b = sum(p[i][0] for p in out["d28"]["per"])
        ga = sum(p[i][1] for p in out["d25a"]["per"]); gb = sum(p[i][1] for p in out["d28"]["per"])
        oa = sum(p[i][2] == "no_result" for p in out["d25a"]["per"]); ob = sum(p[i][2] == "no_result" for p in out["d28"]["per"])
        if (a, ga, oa) != (b, gb, ob):
            print(f"  #{i}: 정답 근거 {a}→{b}, 묶음 인용 {ga}→{gb}, 과잉 거절 {oa}→{ob}")
    print("--- 비관련 답변 위험(pending) 문항")
    for name in out:
        print(" ", name, sorted({i for p in out[name]["per"] for i, v in p.items() if v[0] is None and v[2] == "pending_approval"}))
    for name in out:
        out[name]["per"] = [{str(i): v for i, v in p.items()} for p in out[name]["per"]]
    (HOME / "results_graph" / "d28_vs_d25a_score.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
