"""판정 파일(기본 v3_judgments_r1.json)을 반영해 v3 판정본을 만든다. 동결하지 않는다.

- 정답 묶음 = 정본(v2 gold_chunks) + 판정 '인정'이고 그 G로 지정된 청크. 부분·불인정은 넣지 않는다.
- G 번호는 판정 시트와 같게 문항의 gold_chunks 순서(G1, G2, …)다.
- #38에 근거 요소 '중요한 변경에 재인증 적용(조건부)'을 추가한다(판정 결과).

    python3 -I evals/apply_v3_judgments.py [판정파일] [출력파일]
"""
import json, sys
from pathlib import Path

EV = Path(__file__).resolve().parent
JF = sys.argv[1] if len(sys.argv) > 1 else "v3_judgments_r1.json"
OUT_NAME = sys.argv[2] if len(sys.argv) > 2 else "dataset_v3.judged_r1.jsonl"
J = json.load(open(EV / JF, encoding="utf-8"))
KEY = json.load(open(EV / "v3_judging_key.json", encoding="utf-8"))["items"]


def main():
    by_no = {v["sheet_no"]: k for k, v in KEY.items()}
    accepted = {}  # (qid, gold) -> set(chunk)
    for no, (cid, gs, verdict) in J["items"].items():
        qid, kcid = by_no[no].split(":", 1)
        assert kcid == cid, (no, cid)
        if verdict != "인정":
            continue
        for g in gs.split(","):
            accepted.setdefault((int(qid), g.strip()), set()).add(cid)
    rows = [json.loads(l) for l in open(EV / "dataset_v3.draft.jsonl", encoding="utf-8")]
    stats = {"groups": 0, "equivalents": 0, "groups_with_equivalents": 0}
    for r in rows:
        if r["kind"] != "relevant":
            continue
        groups = []
        for i, g in enumerate(r["gold_chunks"], 1):
            eqs = sorted(accepted.get((r["id"], f"G{i}"), set()) - {g})
            groups.append({"canonical": g, "equivalents": [
                {"chunk_id": c, "status": "accepted", "judge": J["judge"], "source": JF} for c in eqs]})
            stats["groups"] += 1
            stats["equivalents"] += len(eqs)
            stats["groups_with_equivalents"] += bool(eqs)
        r["gold_groups"] = groups
        if r["id"] == 38 and J["element_38"]["add"]:
            e = J["element_38"]
            if not any(x["claim"] == e["claim"] for x in r["evidence_groups"]):
                r["evidence_groups"].append({"claim": e["claim"], "any_of": e["any_of"]})
    out = EV / OUT_NAME
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(stats, "→", out)


if __name__ == "__main__":
    main()
