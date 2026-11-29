"""gen2 그래프 결과 채점(사전 등록: d31_gen2_측정_사전등록_20261110.md). API 호출 없음.
정답 묶음 판정 전이므로 정본 청크 기준. 묶음 판정 후 dataset에 gold_groups가 생기면 묶음 인용도 계산한다.

    python3 -I score_gen2.py [라벨=패턴 ...]   (기본 g2_d31)
"""
import glob, json, statistics as st, sys
from pathlib import Path

HOME = Path(__file__).resolve().parent
DS = {r["id"]: r for r in map(json.loads, open(HOME / "gen_set" / "dataset_gen2.jsonl", encoding="utf-8"))}


def groups(r):
    if r.get("gold_groups"):
        return [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"]} for g in r["gold_groups"]]
    return [set(r["gold_chunks"])]


def stage(c, gold):
    if c.get("error_type"):
        return "오류:" + (c.get("x_error") or c["error_type"])[:40]
    if c["final_status"] == "no_result":
        return "거절:" + str(c.get("failure_reason"))
    hits, graded, cit = set(c.get("x_hit_ids") or []), set(c.get("x_graded_ids") or []), set(c.get("citation_ids") or [])
    if cit & gold:
        return "정답"
    if not hits & gold:
        return "검색 상위5 없음"
    if not graded & gold:
        return "문서 채점 제외"
    return "작성기 미인용"


def main():
    sets = dict(a.split("=", 1) for a in sys.argv[1:]) or {"g2_d31": "results_graph/g2_d31_2026*_r[0-9].jsonl"}
    out = {}
    for name, pat in sets.items():
        files = sorted(glob.glob(str(HOME / pat)))
        ms, per = [], {}
        for f in files:
            rs = [json.loads(l) for l in open(f, encoding="utf-8")][1:]
            assert len(rs) == 50, (f, len(rs))
            m = dict.fromkeys(("gold", "group_cite", "hit5", "over", "risk", "err"), 0)
            for c in rs:
                r = DS[c["id"]]; cit = set(c.get("citation_ids") or [])
                m["err"] += bool(c.get("error_type"))
                if r["kind"] == "relevant":
                    gold = set(r["gold_chunks"])
                    m["gold"] += bool(cit & gold); m["group_cite"] += any(cit & g for g in groups(r))
                    m["hit5"] += bool(set(c.get("x_hit_ids") or []) & gold)
                    m["over"] += c["final_status"] == "no_result"
                    per.setdefault(c["id"], []).append(stage(c, gold))
                else:
                    m["risk"] += c["final_status"] == "pending_approval"
                    if c["final_status"] == "pending_approval":
                        per.setdefault(c["id"], []).append("답변 위험")
            ms.append(m)
        print(name, len(files), "회")
        for k in ms[0]:
            v = [m[k] for m in ms]
            print(f"  {k}: {v} 중앙 {st.median(v)} 합 {sum(v)}")
        print("  --- 놓친 관련 문항·답변 위험 (회차별 단계)")
        for i in sorted(per):
            if any(s != "정답" for s in per[i]):
                print(f"  #{i} {DS[i]['input'][:34]}… {per[i]}")
        out[name] = {"files": [Path(f).name for f in files], "m": ms, "per": {str(i): v for i, v in per.items()}}
    (HOME / "results_graph" / ("score_gen2_" + "_".join(sets) + ".json")).write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
