"""사전 등록 #25: v5 색인 + RRF + 문서군 필터 + 동의어 사전을 v1 관련 15건으로 잰다.

    python evals/run_v5_filter_dict.py v2벡터폴더 v4청크.jsonl 사전폴더

v2 벡터, #24의 오버랩 벡터, 질의 벡터 캐시만 쓰므로 API를 호출하지 않는다.
결과는 evals/results/v5_filter_dict_dataset_v1.json에 저장한다.
"""
import hashlib
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
EMBED_MODEL = "voyageai/voyage-4"
DICT_SHA = "c379b872fd5c6b157d5fcb23032b68fe76dc74ca2acf964afcd3f7e21fe991dd"
KEYS = ("recall@5", "recall@10", "mrr", "ndcg@10")
TOLERANCE = 0.067 + 1e-9


def main(v2_dir: Path, v4_chunks: Path, dict_dir: Path) -> int:
    import numpy as np

    sys.path[:0] = [str(ROOT), str(EVALS), str(dict_dir)]
    from backend.services.artifact_identity import sha256_utf8_lf
    from doc_filter import allowed, route
    from embed_compare import metrics, query_vectors, slug
    from expand import expand, load
    from retrievers import BM25, load_chunks, ngram, rrf
    from run_baseline import _dump

    path = EVALS / "dataset_v1.jsonl"
    sha = sha256_utf8_lf(path)
    if json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") != sha:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1
    dict_path = dict_dir / "dictionary_v0.1.jsonl"
    if hashlib.sha256(dict_path.read_bytes()).hexdigest() != DICT_SHA:
        print("사전이 측정 전 고정한 해시와 다릅니다.")
        return 1
    items = [i for i in load(dict_path) if i["type"] != "not_synonym"]

    rel = [r for r in map(json.loads, path.open(encoding="utf-8")) if r["kind"] == "relevant"]
    questions = [r["input"] for r in rel]
    chunks = load_chunks()
    ids = [c["chunk_id"] for c in chunks]
    known = set(ids)
    src = {c["chunk_id"]: c["source_path"] for c in chunks}

    overlap = []
    for line in v4_chunks.open(encoding="utf-8"):
        row = json.loads(line)
        if row["chunk_id"] in known and row.get("embed_text") and row["embed_text"] != row["text"]:
            overlap.append(row)
    if len(overlap) != 5398:
        print(f"오버랩 행이 {len(overlap)}개입니다(기대 5,398).")
        return 1

    over_path = ROOT / "data" / "emb_api" / "voyageai__voyage-4_v4_overlap.npy"
    over_sha = hashlib.sha256("\n".join(r["chunk_id"] for r in overlap).encode()).hexdigest()
    if json.loads(over_path.with_suffix(".json").read_text())["ids_sha256"] != over_sha:
        print("오버랩 벡터의 행 순서가 다릅니다.")
        return 1
    v2_mat = np.load(v2_dir / f"{slug(EMBED_MODEL)}.npy")
    v2_meta = json.loads((v2_dir / f"{slug(EMBED_MODEL)}.json").read_text())
    if v2_meta["ids_sha256"] != hashlib.sha256("\n".join(ids).encode()).hexdigest():
        print("v2 벡터의 행 순서가 다릅니다.")
        return 1
    query = query_vectors(EMBED_MODEL, questions)

    v5_chunks = chunks + [{**r, "text": r["embed_text"]} for r in overlap]
    indexes = {"v2": (ids, v2_mat, BM25(chunks)),
               "v5": ([c["chunk_id"] for c in v5_chunks], np.concatenate([v2_mat, np.load(over_path)]), BM25(v5_chunks))}

    def unique_top(ordered, groups, n=10):
        seen, out = set(), []
        for cid in ordered:  # 점수순이라 같은 chunk_id는 높은 쪽이 먼저 나온다
            if cid not in seen and allowed(src[cid], groups):
                seen.add(cid)
                out.append(cid)
                if len(out) == n:
                    break
        return out

    def bm25_order(bm, q, added):
        # 원 질문은 가중치 1, 사전 추가어는 항목 가중치. 정답·판정과 무관한 동점은 행 번호로 고정한다.
        weight = {t: 1.0 for t in set(ngram(q))}
        for term, w in added:
            for t in set(ngram(term)):
                weight[t] = max(weight.get(t, 0.0), w)
        score = defaultdict(float)
        for t in sorted(weight):
            plist = bm.post.get(t)
            if not plist:
                continue
            idf = math.log((bm.n - len(plist) + 0.5) / (len(plist) + 0.5) + 1) * weight[t]
            for i, f in plist:
                score[i] += idf * f * (bm.k1 + 1) / (f + bm.k1 * (1 - bm.b + bm.b * bm.dl[i] / bm.avg))
        return [bm.ids[i] for i, _ in sorted(score.items(), key=lambda x: (-x[1], x[0]))]

    def summarize(ranked_by_q):
        per_q = [{"id": r["id"], "ranked": ranked_by_q[r["input"]], **metrics(ranked_by_q[r["input"]], set(r["gold_chunks"]))} for r in rel]
        return {"summary": {k: sum(q[k] for q in per_q) / len(per_q) for k in KEYS}, "per_question": per_q}

    expansions = {q: expand(q, items) for q in questions}
    routes = {q: route(q) for q in questions}
    runs = {}
    for name, (row_ids, mat, bm) in indexes.items():
        order = np.argsort(-(query @ mat.T), axis=1)
        dense_rows = {q: [row_ids[i] for i in order[j]] for j, q in enumerate(questions)}
        added_sets = {"": {q: [] for q in questions},
                      "+사전": {q: expansions[q]["added"] for q in questions},
                      "+사전(가중치1)": {q: [(t, 1.0) for t, _ in expansions[q]["added"]] for q in questions}}
        for dict_label, added in added_sets.items():
            bm_rows = {q: bm25_order(bm, q, added[q]) for q in questions}
            for filt_label, groups in (("", {q: set() for q in questions}), ("+필터", routes)):
                dense_top = {q: unique_top(dense_rows[q], groups[q]) for q in questions}
                bm_top = {q: unique_top(bm_rows[q], groups[q]) for q in questions}
                if not dict_label:
                    runs[f"{name} dense{filt_label}"] = summarize(dense_top)
                runs[f"{name} RRF{filt_label}{dict_label}"] = summarize({q: rrf([bm_top[q], dense_top[q]], 10) for q in questions})

    def check(run, want):
        got = runs[run]["summary"]
        return {m: round(got[m] - v, 3) for m, v in want.items() if abs(got[m] - v) > 0.001}

    exact = {"v2 RRF": {"recall@5": 0.533, "recall@10": 0.767, "mrr": 0.582, "ndcg@10": 0.574},
             "v2 RRF+사전": {"recall@5": 0.567, "recall@10": 0.767, "mrr": 0.582, "ndcg@10": 0.586}}
    d2 = {"v5 dense": {"recall@10": 0.833, "mrr": 0.510}, "v5 RRF": {"recall@10": 0.767, "mrr": 0.582},
          "v5 RRF+필터": {"recall@10": 0.767, "mrr": 0.593}}
    failed = {r: g for r, w in exact.items() if (g := check(r, w))}
    gaps = {r: g for r, w in d2.items() if (g := check(r, w))}
    print("v2 재현 차이", failed or "없음", "/ D2 v5 대조 차이", gaps or "없음")
    if failed or any(abs(v) > TOLERANCE for g in gaps.values() for v in g.values()):
        print("검증 조건을 벗어납니다. 측정을 무효로 합니다.")
        return 1

    target, base = runs["v5 RRF+필터+사전"], runs["v2 RRF"]
    changes = {m: {"better": [a["id"] for a, b in zip(target["per_question"], base["per_question"]) if a[m] > b[m] + 1e-9],
                   "worse": [a["id"] for a, b in zip(target["per_question"], base["per_question"]) if a[m] < b[m] - 1e-9]} for m in KEYS}
    per_q_info = [{"id": r["id"], "groups": sorted(routes[r["input"]]),
                   "gold_allowed": [allowed(src[g], routes[r["input"]]) for g in sorted(r["gold_chunks"])],
                   "added": expansions[r["input"]]["added"], "fired": expansions[r["input"]]["fired"],
                   "held": expansions[r["input"]]["held"]} for r in rel]
    result = {"measured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"), "dataset": path.name,
              "dataset_sha256": sha, "frozen": True, "dictionary_sha256": DICT_SHA, "index_rows": len(v5_chunks), "check_d2_gaps": gaps,
              "runs": runs, "target_vs_v2_rrf": changes, "query_info": per_q_info, "api_calls": 0}
    out = EVALS / "results" / "v5_filter_dict_dataset_v1.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'조합':28s} R@5   R@10  MRR   nDCG@10")
    for name, run in runs.items():
        s = run["summary"]
        print(f"{name:28s} {s['recall@5']:.3f} {s['recall@10']:.3f} {s['mrr']:.3f} {s['ndcg@10']:.3f}")
    print("대상 vs v2 RRF", changes)
    print("필터가 자른 정답", [(q["id"], q["gold_allowed"]) for q in per_q_info if not all(q["gold_allowed"])] or "없음")
    print("문항별 첫 정답 역수", {q["id"]: round(q["mrr"], 3) for q in target["per_question"]})
    print("저장:", out)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4:
        sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
    print(__doc__)
    sys.exit(2)
