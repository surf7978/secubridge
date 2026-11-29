"""그래프 50×3 결과를 v2·v3(동결) 기준으로 채점한다. API 호출 없음.

    python3 -I score_graph_v3.py <라벨>=<파일 패턴> [<라벨>=<파일 패턴> ...]
    예) python3 -I score_graph_v3.py d25a=results_graph/d25a_prune50_*_r[0-9].jsonl d25b=results_graph/d25b_v3base_*_r[0-9].jsonl
"""
import glob, hashlib, json, statistics as st, sys
from pathlib import Path

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME.parent))
from metrics_groups import group_recall_at_k  # noqa: E402

V3_PATH = Path("/Users/kkwakbab/Sync/Kwak/proj3-freeze-v3/evals/dataset_v3.jsonl")
assert hashlib.sha256(V3_PATH.read_bytes()).hexdigest().startswith("99ff0c77"), "v3 해시 불일치"
V3 = {r["id"]: r for r in map(json.loads, open(V3_PATH, encoding="utf-8"))}
V2 = {r["id"]: r for r in map(json.loads, open("/Users/kkwakbab/Sync/Kwak/proj3-snap-8051691/evals/dataset_v2.jsonl", encoding="utf-8"))}


def groups(i):
    return [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"]} for g in V3[i]["gold_groups"]]


def accepted(cit, row):
    eg = row.get("evidence_groups") or []
    return bool(cit & set(row["gold_chunks"])) or (bool(eg) and all(cit & set(e["any_of"]) for e in eg))


def score(path):
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    meta, rs = rows[0], rows[1:]
    assert len(rs) == 50 and meta["dataset_sha256"].startswith("d7f889cc"), (path, len(rs))
    m = dict.fromkeys(("gold", "accept_v2", "accept_v3", "group_cite", "over", "risk", "err", "notrun"), 0)
    r5, cost, per = [], 0.0, {}
    for c in rs:
        i, cit = c["id"], set(c.get("citation_ids") or [])
        cost += sum(r.get("cost_usd") or 0 for r in (c.get("usage") or {}).get("requests", [])) + (c.get("x_rerank_cost") or 0)
        m["err"] += bool(c.get("error_type"))
        m["notrun"] += c.get("error_type") == "NOT_RUN_COST_CAP"
        if V2[i]["kind"] == "relevant":
            g = bool(cit & set(V2[i]["gold_chunks"]))
            gc = any(cit & s for s in groups(i))
            m["gold"] += g; m["group_cite"] += gc
            m["accept_v2"] += accepted(cit, V2[i]); m["accept_v3"] += accepted(cit, V3[i])
            m["over"] += c["final_status"] == "no_result"
            r5.append(group_recall_at_k(c.get("x_hit_ids") or [], groups(i), 5))
            per[i] = [g, gc, c["final_status"], c.get("error_type")]
        else:
            m["risk"] += c["final_status"] == "pending_approval"
            per[i] = [None, None, c["final_status"], c.get("error_type")]
    m["hit_group_r5"] = round(sum(r5) / len(r5), 3)
    m["cost"] = round(cost, 4)
    return meta, m, per


def main():
    out = {}
    for arg in sys.argv[1:]:
        name, pat = arg.split("=", 1)
        files = sorted(glob.glob(str(HOME / pat)))
        assert len(files) >= 3, (name, files)
        runs = [score(f) for f in files]
        summ = {k: {"runs": [r[1][k] for r in runs], "median": st.median([r[1][k] for r in runs]), "sum": round(sum(r[1][k] for r in runs), 4)} for k in runs[0][1]}
        out[name] = {"files": [Path(f).name for f in files], "flags": runs[0][0].get("flags"), "summary": summ, "per": [r[2] for r in runs]}
        print(name, out[name]["flags"])
        for k, v in summ.items():
            print(f"  {k}: {v['runs']} 중앙 {v['median']} 합 {v['sum']}")
    names = list(out)
    if len(names) >= 2:
        a, b = names[0], names[1]
        print(f"--- 관련 문항 3회 합 ({a} → {b}), 다른 문항만")
        for i in sorted(k for k in V2 if V2[k]["kind"] == "relevant"):
            x = [sum(p[i][j] == v for p in out[n]["per"]) if j > 1 else sum(bool(p[i][j]) for p in out[n]["per"]) for n in (a, b) for j, v in ((0, None), (1, None), (2, "no_result"))]
            if x[:3] != x[3:]:
                print(f"  #{i}: 정답 근거 {x[0]}→{x[3]}, 묶음 인용 {x[1]}→{x[4]}, 과잉 거절 {x[2]}→{x[5]}")
        print("--- 오류·비관련 답변")
        for n in names:
            errs = sorted({(i, v[3]) for p in out[n]["per"] for i, v in p.items() if v[3]})
            risk = sorted({i for p in out[n]["per"] for i, v in p.items() if v[0] is None and v[2] == "pending_approval"})
            print(f"  {n}: 오류 {errs} 답변 위험 {risk}")
    for n in out:
        out[n]["per"] = [{str(i): v for i, v in p.items()} for p in out[n]["per"]]
    (HOME / "results_graph" / ("score_v3_" + "_vs_".join(names) + ".json")).write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
