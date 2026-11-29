"""동결한 평가셋으로 검색 베이스라인을 잰다 (D2).

    python evals/run_baseline.py dataset_v1.jsonl                 # v1 30건, 동결 해시 확인 후 측정
    python evals/run_baseline.py dataset_v2.jsonl                 # v2 50건 이상, 동결 해시 확인 후 측정
    python evals/run_baseline.py dataset_v1.jsonl --allow-unfrozen # 동결 전 점검용(결과 파일에 unfrozen 표시)
    python evals/run_baseline.py dataset_v1.jsonl --device cpu     # 장치 지정(기본: CUDA > MPS > CPU 자동)

문항의 corpus_version이 현재 data/manifest.jsonl 해시 앞 12자와 다르면 공식 평가로 인정하지 않는다.

검증: v1은 30건(15/15), v2는 50건 이상(관련·비관련 각각 25건 이상, 균형), 비관련 4종 포함,
관련 질문의 gold_chunks가 모두 실제 고유 청크 id, 비관련은 gold 없음.
지표는 관련 질문에서만 낸다(Recall@5/10, MRR, nDCG@10). 비관련은 정답 순위가 없으므로
방식별 1위 점수만 기록해 이후 거절 임계값을 정하는 근거로 쓴다.
"""
import json
import os
import sys
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.artifact_identity import sha256_utf8_lf
from backend.services.langfuse_service import (
    create_evaluation_score,
    flush_observations,
    observe,
)
from evals.metrics import mrr, ndcg_at_k, recall_at_k
from evals.retrievers import BM25, Dense, load_chunks, rrf_scored

KS = (5, 10)
IRR_TYPES = {"out_of_domain", "unknown_entity", "missing_attribute", "wrong_period"}


def validate(rows: list[dict], valid_ids: set[str]) -> list[str]:
    rel = [r for r in rows if r["kind"] == "relevant"]
    irr = [r for r in rows if r["kind"] == "irrelevant"]
    errs = []
    is_v1 = len(rows) == 30 and len(rel) == 15 and len(irr) == 15
    is_v2 = len(rows) >= 50 and len(rel) == len(irr) and len(rel) >= 25 and len(rows) == len(rel) + len(irr)
    if not (is_v1 or is_v2):
        errs.append(
            f"건수: 전체 {len(rows)}, 관련 {len(rel)}, 비관련 {len(irr)} "
            "(v1은 30/15/15, v2는 50건 이상 균형 및 각 25건 이상이어야 함)"
        )
    if {r.get("irrelevant_type") for r in irr} != IRR_TYPES:
        errs.append("비관련 4종이 모두 들어 있어야 합니다")
    for r in rel:
        if not r["gold_chunks"]:
            errs.append(f"#{r['id']}: gold_chunks 비어 있음(분모 0)")
        for cid in r["gold_chunks"]:
            if cid not in valid_ids:
                errs.append(f"#{r['id']}: {cid}는 고유 청크가 아님")
    errs += [f"#{r['id']}: 비관련인데 gold_chunks가 있음" for r in irr if r["gold_chunks"]]
    return errs


def record_query_scores(
    *, trace_id: str | None, run_id: str, query_id: str, dataset_sha256: str,
    metrics: dict,
) -> int:
    """Attach every relevant-question retrieval metric to its Langfuse trace."""
    if not trace_id:
        return 0
    queued = 0
    for method, values in metrics.items():
        for metric_name, value in values.items():
            score_name = f"{method}_{metric_name.replace('@', '_at_')}"
            queued += bool(create_evaluation_score(
                trace_id=trace_id,
                name=score_name,
                value=value,
                run_id=run_id,
                query_id=query_id,
                dataset_sha256=dataset_sha256,
                retrieval_method=method,
            ))
    return queued


def _dump(result: dict) -> str:
    """최상위 키마다 한 줄, 목록은 원소마다 한 줄로 저장한다(PR diff 분량 축소, 값은 동일)."""
    parts = []
    for k, v in result.items():
        if isinstance(v, list):
            items = ",\n".join("    " + json.dumps(x, ensure_ascii=False) for x in v)
            parts.append(f'  "{k}": [\n{items}\n  ]')
        else:
            parts.append(f'  "{k}": {json.dumps(v, ensure_ascii=False)}')
    return "{\n" + ",\n".join(parts) + "\n}\n"


def _git_provenance() -> tuple[str | None, bool | None]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=2,
        ).stdout
        return commit, bool(status.strip())
    except (OSError, subprocess.SubprocessError):
        return None, None


def corpus_version_matches(rows: list[dict], manifest_sha: str | None) -> bool:
    """모든 문항의 corpus_version이 같고 현재 manifest 해시의 앞 12자와 일치하는지."""
    versions = {r.get("corpus_version") for r in rows}
    return manifest_sha is not None and versions == {manifest_sha[:12]}


def parse_args(argv: list[str]) -> tuple[bool, str | None, list[str]]:
    allow = "--allow-unfrozen" in argv
    device = None
    names = []
    it = iter(argv)
    for a in it:
        if a == "--device":
            device = next(it, None)
        elif not a.startswith("--"):
            names.append(a)
    return allow, device, names


def main(argv: list[str]) -> int:
    allow, device_arg, names = parse_args(argv)
    if len(names) != 1:
        print(__doc__)
        return 2
    path = EVALS / names[0]
    sha = sha256_utf8_lf(path)
    frozen = json.loads((EVALS / "FROZEN.json").read_text()) if (EVALS / "FROZEN.json").exists() else {}
    is_frozen = frozen.get(path.name, {}).get("sha256") == sha
    if not is_frozen and not allow:
        print(f"{path.name}이 동결되지 않았거나 해시가 다릅니다. 판정 후 freeze.py로 동결하세요.")
        return 1

    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    chunks = load_chunks()
    errs = validate(rows, {c["chunk_id"] for c in chunks})
    if errs:
        print("\n".join(errs))
        return 1

    # Load local Langfuse settings only for an actual evaluation run; importing
    # this module from tests must not mutate the surrounding process environment.
    load_dotenv(ROOT / ".env", override=False)

    bm25, dense = BM25(chunks), Dense(chunks, device_arg)
    per_q, irr_scores = [], []
    langfuse_score_count = 0
    run_id = uuid4().hex
    dataset_version = path.stem.removeprefix("dataset_")
    started_at_utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    git_commit, git_dirty = _git_provenance()
    provenance_complete = git_commit is not None and git_dirty is False
    try:
        manifest_sha = sha256_utf8_lf(ROOT / "data" / "manifest.jsonl")
    except (OSError, UnicodeError):
        manifest_sha = None
    provenance_complete = provenance_complete and manifest_sha is not None
    corpus_match = corpus_version_matches(rows, manifest_sha)
    if not corpus_match:
        print("경고: 문항의 corpus_version이 현재 manifest 해시와 다르거나 섞여 있어 공식 평가로 인정하지 않습니다.")
    is_official = is_frozen and provenance_complete and corpus_match
    corpus_id = rows[0]["corpus_version"]
    chunker_version = "v2"
    environment = os.getenv("LANGFUSE_ENVIRONMENT", "local")
    trace_ids = {}
    try:
        for r in rows:
            query_id = f"Q{int(r['id']):03d}"
            with observe("proj3.eval.query", kind="span") as query_span:
                query_span.trace_metadata(
                    run_id=run_id,
                    experiment_id=f"retrieval-baseline-{dataset_version}",
                    condition_id="bm25-dense-rrf",
                    phase="official_eval" if is_official else "retrieval_baseline",
                    started_at_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                    environment=environment,
                    git_commit=git_commit,
                    git_dirty=git_dirty,
                    provenance_complete=provenance_complete,
                    corpus_id=corpus_id,
                    corpus_manifest_sha256=manifest_sha,
                    chunker_version=chunker_version,
                    provenance_hash_format="sha256-utf8-lf-v1",
                    is_official_evaluation=is_official,
                    eval_dataset_id=path.name,
                    eval_dataset_version=path.stem.removeprefix("dataset_"),
                    eval_dataset_sha256=sha,
                    query_id=query_id,
                )
                with observe("proj3.rag.retrieve.bm25", model="bm25-char2gram") as span:
                    b = bm25.search(r["input"], 10)
                    span.retrieval(
                        method="bm25", top_k=10, score_name="bm25", results=b,
                        model_id="bm25-char2gram", corpus_id=corpus_id,
                        corpus_manifest_sha256=manifest_sha, chunker_version=chunker_version,
                        provenance_hash_format="sha256-utf8-lf-v1",
                        index_id="official-chunks-v2",
                        parameters={"ngram_n": 2, "k1": bm25.k1, "b": bm25.b},
                    )
                with observe("proj3.rag.retrieve.dense", model="nlpai-lab/KURE-v1") as span:
                    d = dense.search(r["input"], 10)
                    span.retrieval(
                        method="dense", top_k=10, score_name="cosine_similarity", results=d,
                        model_id="nlpai-lab/KURE-v1", corpus_id=corpus_id,
                        corpus_manifest_sha256=manifest_sha, chunker_version=chunker_version,
                        provenance_hash_format="sha256-utf8-lf-v1",
                        index_id="kure-v1-chunks-v2",
                        parameters={"device": dense.device, "normalized_embeddings": True,
                                    "similarity": "cosine"},
                    )
                fused = rrf_scored([[cid for cid, _ in b], [cid for cid, _ in d]], 10, K=60)
                with observe("proj3.rag.retrieve.rrf") as span:
                    span.retrieval(
                        method="rrf", top_k=10, score_name="reciprocal_rank_fusion",
                        results=fused, model_id="rrf-k60", corpus_id=corpus_id,
                        corpus_manifest_sha256=manifest_sha, chunker_version=chunker_version,
                        provenance_hash_format="sha256-utf8-lf-v1",
                        index_id="official-chunks-v2", parameters={"rrf_k": 60},
                    )
                trace_id = query_span.trace_id
            if trace_id:
                trace_ids[query_id] = trace_id

            ranked = {"bm25": [c for c, _ in b], "dense": [c for c, _ in d],
                      "rrf": [cid for cid, _ in fused]}
            if r["kind"] == "irrelevant":
                row = {"id": r["id"], "type": r["irrelevant_type"],
                       "top1_bm25": b[0][1] if b else None,
                       "top1_dense": d[0][1] if d else None}
                if query_id in trace_ids:
                    row["langfuse_trace_id"] = trace_ids[query_id]
                irr_scores.append(row)
                continue
            gold = set(r["gold_chunks"])
            row = {"id": r["id"], "gold": sorted(gold), "ranked": ranked, "metrics": {
                m: {**{f"recall@{k}": recall_at_k(rk, gold, k) for k in KS}, "mrr": mrr(rk, gold), "ndcg@10": ndcg_at_k(rk, gold, 10)}
                for m, rk in ranked.items()}}
            if query_id in trace_ids:
                row["langfuse_trace_id"] = trace_ids[query_id]
                langfuse_score_count += record_query_scores(
                    trace_id=trace_ids[query_id],
                    run_id=run_id,
                    query_id=query_id,
                    dataset_sha256=sha,
                    metrics=row["metrics"],
                )
            per_q.append(row)
    finally:
        langfuse_flush_completed = flush_observations()
    summary = {m: {key: sum(q["metrics"][m][key] for q in per_q) / len(per_q) for key in per_q[0]["metrics"][m]}
               for m in ("bm25", "dense", "rrf")}

    kst = timezone(timedelta(hours=9))
    result = {
        "run_id": run_id,
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "provenance_complete": provenance_complete,
        "is_official_evaluation": is_official,
        "started_at_utc": started_at_utc,
        "langfuse_flush_completed": langfuse_flush_completed,
        "langfuse_trace_count": len(trace_ids),
        "langfuse_score_count": langfuse_score_count,
        "corpus_manifest_sha256": manifest_sha,
        "provenance_hash_format": "sha256-utf8-lf-v1",
        "measured_at_kst": datetime.now(kst).isoformat(timespec="seconds"),
        "dataset": path.name, "dataset_sha256": sha, "frozen": is_frozen,
        "corpus_version": rows[0]["corpus_version"], "corpus_version_match": corpus_match,
        "unique_chunks": len(chunks),
        "config": {"chunker": "v2", "bm25": "char 2-gram, k1=1.5, b=0.75", "dense": f"nlpai-lab/KURE-v1 (local, {dense.device})",
                   "rrf": "K=60", "retrieved": 10, "unit": "chunk_id"},
        f"summary_relevant_{len(per_q)}": summary, "per_question": per_q, "irrelevant_top1_scores": irr_scores,
    }
    suffix = "" if is_official else ("_unfrozen" if not is_frozen else (
        "_provenance_incomplete" if not provenance_complete else "_corpus_mismatch"))
    out = EVALS / "results" / f"baseline_{path.stem}{suffix}.json"
    out.write_text(_dump(result), encoding="utf-8")
    print(f"{'방식':6s}" + "".join(f"{k:>11s}" for k in summary["bm25"]))
    for m, s in summary.items():
        print(f"{m:6s}" + "".join(f"{v:11.3f}" for v in s.values()))
    print("저장:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
