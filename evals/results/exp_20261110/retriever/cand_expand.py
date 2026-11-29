"""Cohere 재정렬 후보 수 확대(N=30, 50). 사전 등록: 후보확대_Cohere_사전등록_20261110.md
저장소 코드는 바꾸지 않는다. 키 값은 출력하지 않는다. 검색·지표 함수는 llm_rerank.py를 재사용한다.

    ~/.venvs/proj3-8051691/bin/python cand_expand.py gen1 [--limit=2]
    ~/.venvs/proj3-8051691/bin/python cand_expand.py frozen <N>
"""
from concurrent.futures import ThreadPoolExecutor
import json, sys, time
from pathlib import Path

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME))
import llm_rerank as L  # noqa: E402

L.CAP = 0.40
L.LEDGER = HOME / "cand_expand_ledger.json"
L.state = json.loads(L.LEDGER.read_text()) if L.LEDGER.exists() else {"spent": 0.0, "calls": {}}


def lists(q):
    groups = L.route(q)
    src = lambda c: L.by_id[c]["source_path"]  # noqa: E731
    fb = [c for c, _ in L.searcher.search(q, len(L.by_id)) if L.allowed(src(c), groups)]
    fd = [c for c in L.hybrid.dense_ranked(q, L.searcher.ids) if L.allowed(src(c), groups)]
    return fb, fd


def cohere(q, pool):
    for attempt in range(5):
        L.guard()
        try:
            out = L.post("rerank", {"model": L.COHERE, "query": q, "documents": [L.text(c) for c in pool]})
            L.charge(L.COHERE, (out.get("usage") or {}).get("cost"))
            s = {pool[r["index"]]: r["relevance_score"] for r in out["results"]}
            if set(s) != set(pool):
                raise ValueError("응답 문서 수 불일치")
            return [pool[i] for i in sorted(range(len(pool)), key=lambda i: (-s[pool[i]], i))], None
        except SystemExit:
            raise
        except Exception as e:
            print("cohere 재시도", attempt, type(e).__name__, flush=True)
            time.sleep(3 * (attempt + 1))
    return None, "cohere 실패"


def run(rows, base, ns):
    def one(r):
        fb, fd = lists(r["input"])
        o = {"id": r["id"], "base": base[r["id"]], "fails": []}
        for n in ns:
            pool = [c for c, _ in L.hybrid.rrf_fuse([fb[:n], fd[:n]])]
            ranked, err = cohere(r["input"], pool)
            if err:
                o["fails"].append(n)
                ranked = base[r["id"]]
            o[f"n{n}"] = ranked
            o[f"n{n}_superset"] = set(base[r["id"]]) <= set(pool)
        return o
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, rows))


def report(res, ds, ns, name):
    keys = ["base"] + [f"n{n}" for n in ns]
    P = {k: L.per(res, ds, k) for k in keys}
    A = {k: L.avg(v) for k, v in P.items()}
    for k in keys:
        g = lambda o: set(ds[o["id"]]["gold_chunks"])  # noqa: E731
        A[k]["inpool"] = round(sum(len(set(o[k]) & g(o)) / len(g(o)) for o in res) / len(res), 3)
        A[k]["pool"] = round(sum(len(o[k]) for o in res) / len(res), 1)
    C = {k: L.compare(P[k], P["base"]) for k in keys[1:]}
    cons = {f"n{n}": [o["id"] for o in res if not o[f"n{n}_superset"]] for n in ns}
    fails = [(o["id"], o["fails"]) for o in res if o["fails"]]
    for k in keys:
        print(name, k, A[k], flush=True)
    for k in C:
        print(name, k, "vs base", C[k], flush=True)
    print(name, "기준 후보 미포함 문항", cons, "실패", fails, "누적 비용", round(L.state["spent"], 4), L.state["calls"], flush=True)
    return {"avg": A, "cmp": C, "per": P, "consistency": cons, "fails": fails}


def main():
    action = sys.argv[1]
    limit = next((int(a.split("=")[1]) for a in sys.argv[2:] if a.startswith("--limit=")), None)
    if action == "gen1":
        rows = L.load(HOME / "gen_set" / "dataset_gen1.jsonl")
        assert len(rows) == 25
        base = {o["id"]: o["cohere"] for o in json.load(open(HOME / "llm_rerank_gen1.json"))["rows"]}
        rows = rows[:limit] if limit else rows
        ns = [30, 50]
        out = HOME / ("cand_expand_gen1_check.json" if limit else "cand_expand_gen1.json")
    elif action == "frozen":
        rows = L.load(L.ROOT / "evals" / "dataset_v2.jsonl", "d7f889cc")
        assert len(rows) == 25
        base = {o["id"]: o["ranked"] for o in json.load(open(HOME / "retr_improve_explore.json"))["rows"]}
        ns = [int(x) for x in sys.argv[2:]]
        out = HOME / "cand_expand_frozen.json"
    else:
        raise SystemExit(action)
    ds = {r["id"]: r for r in rows}
    b = L.avg(L.per([{"id": i, "base": base[i]} for i in ds], ds, "base"))
    print("기준 재현", b, flush=True)
    if action == "frozen" and (b["r5"], b["mrr"]) != (0.757, 0.601):
        raise SystemExit("저장값 재현 실패")
    res = run(rows, base, ns)
    rep = report(res, ds, ns, action)
    out.write_text(json.dumps({"label": "비공식, 사전 등록 후보확대_Cohere_사전등록_20261110.md", **rep, "rows": res, "spent": L.state},
                              ensure_ascii=False, indent=1))
    print("저장", out, flush=True)


if __name__ == "__main__":
    main()
