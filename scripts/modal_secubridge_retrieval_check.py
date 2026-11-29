"""Measure self-hosted retrieval on the existing v3 r2 grouped benchmark."""

import json
from pathlib import Path
from statistics import mean
from time import monotonic

import modal

from backend.rag import local_models
from scripts.modal_secubridge_model import download_image, gpu_runtime


ROOT = Path(__file__).resolve().parents[1]
CACHE_ROOT = "/retrieval-cache"
CACHE = Path(CACHE_ROOT)

app = modal.App("secubridge-retrieval-check")
cache = modal.Volume.from_name("secubridge-retrieval-cache", create_if_missing=True)
for relative in (
    "scripts/modal_secubridge_retrieval_check.py", "backend/rag/local_models.py", "backend/services/artifact_identity.py",
):
    download_image = download_image.add_local_file(ROOT / relative, f"/app/{relative}")
gpu_image = gpu_runtime.uv_pip_install(
    "pydantic>=2.9", "python-dotenv>=1", "rank-bm25>=0.2", "langfuse==5.0.4",
)
gpu_image = gpu_image.add_local_dir(ROOT / "backend", "/app/backend", ignore=["**/__pycache__", "**/.env*", "**/*.pyc"])
for relative in (
    "data/chunks.jsonl", "evals/FROZEN.json", "evals/dataset_v3.jsonl", "evals/ci_service_gate_v3.jsonl",
    "evals/ci_baseline_v3_service.json", "evals/ci_service_gate.py", "evals/metrics_groups.py",
    "scripts/modal_secubridge_model.py", "scripts/modal_secubridge_retrieval_check.py",
):
    gpu_image = gpu_image.add_local_file(ROOT / relative, f"/app/{relative}")


@app.function(image=download_image, cpu=2, memory=3072, timeout=900,
              volumes={CACHE_ROOT: cache}, include_source=False)
def download_weights() -> None:
    from huggingface_hub import snapshot_download

    for model in (local_models.EMBEDDING_MODEL, local_models.RERANK_MODEL):
        snapshot_download(
            repo_id=model[0], revision=model[1], local_dir=local_models.model_path(CACHE, model),
            allow_patterns=["*.json", "*.safetensors", "*.model"],
        )
    cache.commit()


@app.function(image=gpu_image, gpu=["L4", "A10"], cpu=3, memory=8192, timeout=1200,
              min_containers=0, max_containers=1, scaledown_window=5,
              volumes={CACHE_ROOT: cache}, include_source=False)
def measure() -> dict:
    import numpy as np
    from backend.rag.hybrid import rank_candidates, rerank_document
    from backend.rag.retrieve import CHUNKS, load_index
    from evals.ci_service_gate import DEFAULT_BASELINE, FIXTURE, _check_inputs
    from evals.metrics_groups import group_mrr, group_recall_at_k

    baseline = json.loads(DEFAULT_BASELINE.read_text(encoding="utf-8"))
    _check_inputs(baseline)
    rows = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 25
    searcher, by_id = load_index()
    matrix_path, corpus_sha = local_models.vector_path(CACHE, CHUNKS, searcher.ids)
    started = monotonic()
    reused = matrix_path.is_file()
    if reused:
        stamp = matrix_path.stat()
        matrix = local_models.load_matrix(matrix_path, stamp.st_mtime_ns, stamp.st_size, len(searcher.ids))
    else:
        matrix = local_models.encode(CACHE, [by_id[chunk_id]["text"] for chunk_id in searcher.ids], device="cuda")
        with matrix_path.with_suffix(".tmp").open("wb") as handle:
            np.save(handle, matrix)
        matrix_path.with_suffix(".tmp").replace(matrix_path)
        cache.commit()
    index_elapsed = round(monotonic() - started, 2)
    print(f"KURE_INDEX_READY chunks={len(searcher.ids)} seconds={index_elapsed} reused={reused}", flush=True)

    def rerank(query, ids):
        documents = [rerank_document(by_id[chunk_id]) for chunk_id in ids]
        return local_models.rerank(CACHE, query, documents, device="cuda"), 0.0

    metrics = {"kure_rrf": [], "kure_bge": []}
    durations = []
    for row in rows:
        query = row["input"]
        started = monotonic()
        vector = local_models.encode(CACHE, [query], device="cuda")[0]
        dense = local_models.rank_dense(matrix, vector, searcher.ids)
        sparse = searcher.search(query, len(by_id))
        groups = [set(group) for group in row["gold_groups"]]
        for label, scorer in (("kure_rrf", lambda _, ids: ([0.0] * len(ids), 0.0)), ("kure_bge", rerank)):
            result = rank_candidates(
                query, question=query, k=5,
                source_of=lambda chunk_id: by_id[chunk_id]["source_path"],
                bm25_search=lambda _: sparse, dense_search=lambda _: dense, rerank_scores=scorer,
            )
            if result.degraded or not result.ranked:
                raise RuntimeError(f"LOCAL_RETRIEVAL_FAILED {label} Q{row['id']:03d}")
            ids = [chunk_id for chunk_id, _ in result.ranked]
            metrics[label].append((group_recall_at_k(ids, groups, 5), group_mrr(ids, groups)))
        durations.append(monotonic() - started)

    result = {
        "questions": len(rows), "corpus_sha256": corpus_sha, "index_seconds": index_elapsed,
        "index_reused": reused, "mean_query_seconds": round(mean(durations), 3),
        "recorded_hybrid": baseline["metrics"],
        **{key: {"recall_at_5": mean(r[0] for r in values), "mrr": mean(r[1] for r in values)}
           for key, values in metrics.items()},
    }
    print("LOCAL_RETRIEVAL_RESULT", json.dumps(result), flush=True)
    return result


@app.local_entrypoint()
def benchmark():
    download_weights.remote()
    print(measure.remote())
    print(measure_service.remote())


@app.function(
    image=gpu_image, cpu=4, memory=8192, timeout=270, min_containers=0, max_containers=1,
    volumes={CACHE_ROOT: cache}, include_source=False,
    env={"LOCAL_RAG_ROOT": CACHE_ROOT, "SECU_LLM_PROVIDER": "modal", "DEMO_MODE": "0",
         "LANGFUSE_ENABLED": "0", "OMP_NUM_THREADS": "4", "OPENBLAS_NUM_THREADS": "1",
         "TOKENIZERS_PARALLELISM": "false"},
)
def measure_service() -> dict:
    from backend.rag.hybrid import dense_ranked, hybrid_retrieve
    from backend.rag.retrieve import load_index

    query = "소프트웨어 개발보안 가이드의 SQL 삽입 항목에서 바인딩 변수를 사용하는 조치 기준은 무엇인가요?"
    cache.reload()
    started = monotonic()
    result = hybrid_retrieve(query, question=query, k=5)
    if result.degraded == "bm25_only":
        dense_ranked(query, load_index()[0].ids)
    if len(result) != 5 or result.degraded or result.rerank_calls != 1:
        raise RuntimeError(f"PERSONAL_RETRIEVER_SERVICE_FAILED degraded={result.degraded}")
    measured = {"candidates": len(result), "rerank_calls": result.rerank_calls,
                "cold_seconds": round(monotonic() - started, 2)}
    started = monotonic()
    warm_result = hybrid_retrieve(query, question=query, k=5)
    if [row["chunk_id"] for row in warm_result] != [row["chunk_id"] for row in result] or warm_result.degraded:
        raise RuntimeError("PERSONAL_RETRIEVER_RANKING_UNSTABLE")
    measured["warm_seconds"] = round(monotonic() - started, 2)
    print("LOCAL_RETRIEVAL_SERVICE_RESULT", json.dumps(measured), flush=True)
    return measured


@app.local_entrypoint()
def smoke_service():
    print(measure_service.remote())
