"""Cohere 재정렬 입력에 문서명·섹션 붙이기. 사전 등록: Cohere_문서명입력_사전등록_20261110.md
후보는 11/05 저장 Cohere 순위의 후보 전체를 그대로 쓴다. 저장소 코드는 바꾸지 않는다. 키 값은 출력하지 않는다.

    ~/.venvs/proj3-8051691/bin/python cohere_context.py [--limit=2]
"""
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import PurePosixPath, Path
import json, os, sys, time, unicodedata

HOME = Path(__file__).resolve().parent
sys.path[:0] = [str(HOME), str(HOME.parent)]
import llm_rerank as L  # noqa: E402  (색인·키 로딩·post·charge 재사용)
from metrics_groups import group_mrr, group_recall_at_k  # noqa: E402

L.CAP = 0.20
L.LEDGER = HOME / "cohere_context_ledger.json"
L.state = json.loads(L.LEDGER.read_text()) if L.LEDGER.exists() else {"spent": 0.0, "calls": {}}
V3 = HOME.parent / "dataset_v3.judged_r1.jsonl"


def with_context(cid):
    c = L.by_id[cid]
    head = "문서: " + unicodedata.normalize("NFC", PurePosixPath(c["source_path"]).stem)
    if c.get("section") and str(c["section"]).strip() not in ("", "None"):
        head += "\n섹션: " + str(c["section"])
    return head + "\n\n" + L.text(cid)


def rerank(q, pool):
    for attempt in range(5):
        L.guard()
        try:
            out = L.post("rerank", {"model": L.COHERE, "query": q, "documents": [with_context(c) for c in pool]})
            L.charge(L.COHERE, (out.get("usage") or {}).get("cost"))
            s = {pool[r["index"]]: r["relevance_score"] for r in out["results"]}
            if set(s) != set(pool):
                raise ValueError("응답 문서 수 불일치")
            return [pool[i] for i in sorted(range(len(pool)), key=lambda i: (-s[pool[i]], i))]
        except SystemExit:
            raise
        except Exception as e:
            print("cohere 재시도", attempt, type(e).__name__, flush=True)
            time.sleep(3 * (attempt + 1))
    return None


def sign_p(u, d):
    n = u + d
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(u, d) + 1)) / 2 ** n)


def main():
    limit = next((int(a.split("=")[1]) for a in sys.argv[1:] if a.startswith("--limit=")), None)
    rows = L.load(L.ROOT / "evals" / "dataset_v2.jsonl", "d7f889cc")
    v3 = {r["id"]: r for r in map(json.loads, open(V3, encoding="utf-8")) if r["kind"] == "relevant"}
    ds = {r["id"]: r for r in rows}
    saved = {o["id"]: o["ranked"] for o in json.load(open(HOME / "retr_improve_explore.json"))["rows"]}
    rows = rows[:limit] if limit else rows
    with ThreadPoolExecutor(4) as ex:
        new = dict(zip([r["id"] for r in rows], ex.map(lambda r: rerank(r["input"], saved[r["id"]]), rows)))
    fails = [i for i, v in new.items() if v is None]
    G = lambda i: [{g["canonical"]} | {e["chunk_id"] for e in g["equivalents"]} for g in v3[i]["gold_groups"]]  # noqa: E731
    per = {}
    for name, rk in (("cohere", {i: saved[i] for i in new}), ("context", {i: (v or saved[i]) for i, v in new.items()})):
        per[name] = {i: {"v2_r5": L.recall_at_k(r, set(ds[i]["gold_chunks"]), 5), "v2_mrr": L.mrr(r, set(ds[i]["gold_chunks"])),
                         "v3_r5": group_recall_at_k(r, G(i), 5), "v3_mrr": group_mrr(r, G(i)),
                         "top1": float(r[0] in set().union(*G(i)))} for i, r in rk.items()}
    avg = {n: {k: round(sum(p[k] for p in P.values()) / len(P), 3) for k in ("v2_r5", "v2_mrr", "v3_r5", "v3_mrr", "top1")} for n, P in per.items()}
    for n in avg:
        avg[n]["top1"] = int(round(avg[n]["top1"] * len(new)))
        print(n, avg[n], flush=True)
    cmp = {}
    for m in ("v2_r5", "v2_mrr", "v3_r5", "v3_mrr"):
        up = [i for i in new if per["context"][i][m] > per["cohere"][i][m] + 1e-9]
        dn = [i for i in new if per["context"][i][m] < per["cohere"][i][m] - 1e-9]
        cmp[m] = {"up": up, "down": dn, "p": round(sign_p(len(up), len(dn)), 3)}
        print(m, "좋아짐", up, "나빠짐", dn, "p", cmp[m]["p"], flush=True)
    print("실패", fails, "누적 비용", round(L.state["spent"], 4), L.state["calls"], flush=True)
    out = HOME / ("cohere_context_check.json" if limit else "cohere_context_frozen.json")
    out.write_text(json.dumps({"label": "비공식, 사전 등록 Cohere_문서명입력_사전등록_20261110.md", "avg": avg, "cmp": cmp, "fails": fails,
                               "per": {n: {str(i): v for i, v in P.items()} for n, P in per.items()},
                               "rows": {str(i): v for i, v in new.items()}, "spent": L.state}, ensure_ascii=False, indent=1))
    print("저장", out, flush=True)


if __name__ == "__main__":
    main()
