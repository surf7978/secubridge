"""D3 임베딩 모델 비교(사전 등록 #5): dense를 모델 하나로만 바꿔 v1을 잰다.

    DEMO_MODE=0 python evals/embed_compare.py embed openai/text-embedding-3-small   # 코퍼스 색인(API, 비용 발생)
    HF_HUB_OFFLINE=1 python evals/embed_compare.py eval dataset_v1.jsonl             # 색인된 모델 전부 + KURE 기준 비교

코퍼스 벡터는 data/emb_api/{slug}.npy(L2 정규화, 고유 청크 순서)에 저장하고 커밋하지 않는다.
질의 벡터는 evals/results/embed_queries_{slug}.json에 캐시해, 캐시가 있으면 eval은 키 없이 돈다.
호출은 backend/services/llm.py의 embed()를 거친다. 키는 저장소 루트 .env에서 실행 중에만 읽는다.
"""
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
load_dotenv(ROOT / ".env", override=False)

from metrics import mrr, ndcg_at_k, recall_at_k  # noqa: E402
from retrievers import BM25, Dense, load_chunks, rrf  # noqa: E402
from run_baseline import _dump, validate  # noqa: E402

from backend.services.artifact_identity import sha256_utf8_lf  # noqa: E402
from backend.services import llm  # noqa: E402

OUT = ROOT / "data" / "emb_api"
BATCH, WORKERS, BUDGET_USD = 64, 2, 2.0
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
QUERY_PREFIX = {"qwen/qwen3-embedding-8b":
                "Instruct: Given a question, retrieve relevant passages that answer the question\nQuery: "}


def slug(model: str) -> str:
    return model.replace("/", "__").replace(":", "_")  # Windows 파일 이름에 : 불가


def _norm(m: np.ndarray) -> np.ndarray:
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def embed_corpus(model: str) -> int:
    chunks = load_chunks()
    ids = [c["chunk_id"] for c in chunks]
    texts = [CTRL.sub(" ", c["text"]) for c in chunks]
    OUT.mkdir(parents=True, exist_ok=True)
    part = OUT / f"{slug(model)}.partial.npz"
    done = dict(np.load(part, allow_pickle=False)) if part.exists() else {}
    acc = {k: float(done.pop(k)) if k in done else 0.0 for k in ("_cost", "_tokens", "_seconds")}  # 이어 하기 전 누적값
    todo = [s for s in range(0, len(texts), BATCH) if str(s) not in done]
    spent, tokens, t0 = 0.0, 0, time.perf_counter()

    def run(s):
        return s, llm.embed(texts[s:s + BATCH], model=model)

    def save():
        np.savez(part, _cost=np.array(acc["_cost"] + spent), _tokens=np.array(acc["_tokens"] + tokens),
                 _seconds=np.array(acc["_seconds"] + time.perf_counter() - t0), **done)

    try:
        with ThreadPoolExecutor(WORKERS) as ex:
            for n, (s, r) in enumerate(ex.map(run, todo), 1):
                done[str(s)] = np.asarray(r["vectors"], dtype="float32")
                spent += r["cost_usd"] or 0.0
                tokens += r["prompt_tokens"] or 0
                if acc["_cost"] + spent > BUDGET_USD:
                    raise RuntimeError(f"비용 상한 초과: ${acc['_cost'] + spent:.4f}")
                if n % 20 == 0:  # 중간 저장과 진행 표시(중단돼도 이어 할 수 있게)
                    save()
                    print(f"{model}: {len(done)}/{-(-len(texts) // BATCH)}묶음, ${acc['_cost'] + spent:.4f}", file=sys.stderr, flush=True)
    finally:
        save()
    mat = _norm(np.concatenate([done[str(s)] for s in range(0, len(texts), BATCH)]))
    np.save(OUT / f"{slug(model)}.npy", mat)
    meta = {"model": model, "dim": int(mat.shape[1]), "n": len(ids), "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest(),
            "cost_usd_total": acc["_cost"] + spent, "prompt_tokens_total": int(acc["_tokens"] + tokens),
            "seconds_total": acc["_seconds"] + time.perf_counter() - t0, "batches_this_run": len(todo),
            "resumed": bool(acc["_seconds"])}
    (OUT / f"{slug(model)}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    part.unlink()
    print(json.dumps(meta, ensure_ascii=False))
    return 0


def query_vectors(model: str, questions: list[str]) -> np.ndarray:
    path = EVALS / "results" / f"embed_queries_{slug(model)}.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    need = [q for q in questions if q not in cache]
    if need:
        r = llm.embed([QUERY_PREFIX.get(model, "") + q for q in need], model=model)
        cache.update(dict(zip(need, r["vectors"])))
        path.write_text(json.dumps(cache, ensure_ascii=False) + "\n", encoding="utf-8")
    return _norm(np.asarray([cache[q] for q in questions], dtype="float32"))


def metrics(ranked: list[str], gold: set[str]) -> dict:
    return {"recall@5": recall_at_k(ranked, gold, 5), "recall@10": recall_at_k(ranked, gold, 10),
            "mrr": mrr(ranked, gold), "ndcg@10": ndcg_at_k(ranked, gold, 10)}


def evaluate(name: str) -> int:
    path = EVALS / name
    sha = sha256_utf8_lf(path)
    if json.loads((EVALS / "FROZEN.json").read_text()).get(path.name, {}).get("sha256") != sha:
        print(f"{path.name}이 동결본과 해시가 다릅니다.")
        return 1
    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    chunks = load_chunks()
    ids = [c["chunk_id"] for c in chunks]
    errs = validate(rows, set(ids))
    if errs:
        print("\n".join(errs))
        return 1
    rel = [r for r in rows if r["kind"] == "relevant"]
    bm25 = BM25(chunks)
    bm = {r["id"]: [c for c, _ in bm25.search(r["input"], 10)] for r in rel}

    kure = Dense(chunks)
    dense_lists = {"nlpai-lab/KURE-v1 (local)": {r["id"]: [c for c, _ in kure.search(r["input"], 10)] for r in rel}}
    index_meta = {}
    for meta_path in sorted(OUT.glob("*.json")):
        meta = json.loads(meta_path.read_text())
        if meta["ids_sha256"] != hashlib.sha256("\n".join(ids).encode()).hexdigest():
            raise RuntimeError(f"{meta['model']}: 색인 청크 순서가 현재 청크와 다릅니다")
        mat = np.load(OUT / f"{slug(meta['model'])}.npy")
        qv = query_vectors(meta["model"], [r["input"] for r in rel])
        top = np.argsort(-(qv @ mat.T), axis=1)[:, :10]
        dense_lists[meta["model"]] = {r["id"]: [ids[i] for i in top[j]] for j, r in enumerate(rel)}
        index_meta[meta["model"]] = meta

    result_models = {}
    base_key = "nlpai-lab/KURE-v1 (local)"
    for model, lists in dense_lists.items():
        per_q = []
        for r in rel:
            gold = set(r["gold_chunks"])
            per_q.append({"id": r["id"], "dense": metrics(lists[r["id"]], gold),
                          "rrf": metrics(rrf([bm[r["id"]], lists[r["id"]]], 10), gold)})
        avg = {kind: {k: sum(q[kind][k] for q in per_q) / len(per_q) for k in per_q[0][kind]} for kind in ("dense", "rrf")}
        result_models[model] = {"summary_relevant_15": avg, "per_question": per_q, "index": index_meta.get(model)}
    base = {q["id"]: q for q in result_models[base_key]["per_question"]}
    for model, res in result_models.items():
        res["vs_kure"] = {f"{kind}_{m}": {"better": [q["id"] for q in res["per_question"] if q[kind][m] > base[q["id"]][kind][m] + 1e-9],
                                          "worse": [q["id"] for q in res["per_question"] if q[kind][m] < base[q["id"]][kind][m] - 1e-9]}
                          for kind in ("dense", "rrf") for m in ("recall@10", "mrr")}

    kst = timezone(timedelta(hours=9))
    result = {"measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"), "dataset": path.name,
              "dataset_sha256": sha, "frozen": True, "unique_chunks": len(chunks),
              "config": {"bm25": "char 2-gram, k1=1.5, b=0.75", "rrf": "K=60 of bm25@10 + dense@10", "query_prefix": QUERY_PREFIX,
                         "unit": "chunk_id"},
              "models": result_models}
    out = EVALS / "results" / f"embed_compare_{path.stem}.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'모델':34s}{'dense R@10':>11s}{'dense MRR':>10s}{'RRF R@10':>10s}{'RRF MRR':>9s}  dense R@10 vs KURE(좋아짐/나빠짐)")
    for model, res in result_models.items():
        s, v = res["summary_relevant_15"], res["vs_kure"]["dense_recall@10"]
        print(f"{model:34s}{s['dense']['recall@10']:11.3f}{s['dense']['mrr']:10.3f}{s['rrf']['recall@10']:10.3f}{s['rrf']['mrr']:9.3f}  {v['better']} / {v['worse']}")
    print("저장:", out)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "embed":
        sys.exit(embed_corpus(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "eval":
        sys.exit(evaluate(sys.argv[2]))
    print(__doc__)
    sys.exit(2)
