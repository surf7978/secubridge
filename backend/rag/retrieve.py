"""공식 청크에 기존 BM25를 연결한다. 업무 API·모델·그래프는 연결하지 않는다."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
from threading import RLock

from backend.contracts import ComponentNotConfigured
from backend.rag.bm25 import BM25, load_chunks
from backend.services.artifact_identity import sha256_utf8_lf
from backend.services.langfuse_service import current_observation, runtime_git_provenance, traced

CHUNKS = Path(__file__).resolve().parents[2] / "data/chunks.jsonl"
MANIFEST = CHUNKS.with_name("manifest.jsonl")
_INDEX_LOCK = RLock()


@lru_cache(maxsize=1)
def _index(path: str, mtime_ns: int, size: int):
    rows = load_chunks(Path(path))
    return BM25(rows), {row["chunk_id"]: row for row in rows}


@lru_cache(maxsize=2)
def _manifest_trace_identity(path: str, mtime_ns: int, size: int):
    manifest = Path(path)
    try:
        digest = sha256_utf8_lf(manifest)
    except (OSError, UnicodeError):
        return None, None
    try:
        with manifest.open(encoding="utf-8-sig") as handle:
            first = handle.readline()
        chunker = json.loads(first).get("chunker")
        if not isinstance(chunker, str):
            chunker = None
    except (OSError, ValueError):
        chunker = None
    return digest, chunker


def _corpus_trace_identity():
    try:
        stamp = MANIFEST.stat()
    except OSError:
        return None, None
    return _manifest_trace_identity(str(MANIFEST), stamp.st_mtime_ns, stamp.st_size)


def load_index():
    if not CHUNKS.is_file():
        raise ComponentNotConfigured("CORPUS")
    stamp = CHUNKS.stat()
    with _INDEX_LOCK:
        return _index(str(CHUNKS.resolve()), stamp.st_mtime_ns, stamp.st_size)


@traced("proj3.rag.retrieve", kind="span", model="bm25-char2gram")
def retrieve(question: str, *, k: int = 5) -> list[dict]:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("QUESTION_REQUIRED")
    if type(k) is not int or k < 1:
        raise ValueError("POSITIVE_K_REQUIRED")
    searcher, by_id = load_index()
    result = []
    for chunk_id, score in searcher.search(question, k):
        row = deepcopy(by_id[chunk_id])
        row.update(score=score, retrieval_method="bm25")
        result.append(row)
    record_retrieval_trace(
        method="bm25", score_name="bm25", k=k, hits=result, model_id="bm25-char2gram",
        parameters={"ngram_n": 2, "k1": searcher.k1, "b": searcher.b},
    )
    return result


def record_retrieval_trace(*, method, score_name, k, hits, model_id, parameters) -> None:
    manifest_sha, chunker_version = _corpus_trace_identity()
    observation = current_observation()
    if observation.trace_id:
        commit, dirty = runtime_git_provenance()
        observation.trace_metadata(
            corpus_id=manifest_sha[:12] if manifest_sha else None,
            corpus_manifest_sha256=manifest_sha,
            chunker_version=chunker_version,
            provenance_hash_format="sha256-utf8-lf-v1",
            provenance_complete=commit is not None and dirty is False and manifest_sha is not None,
            is_official_evaluation=False,
        )
    observation.retrieval(
        method=method,
        top_k=k,
        score_name=score_name,
        results=[(row["chunk_id"], row["score"]) for row in hits[:10]],
        result_count=len(hits),
        model_id=model_id,
        corpus_id=manifest_sha[:12] if manifest_sha else None,
        corpus_manifest_sha256=manifest_sha,
        chunker_version=chunker_version,
        provenance_hash_format="sha256-utf8-lf-v1",
        index_id="official-chunks-v2",
        parameters=parameters,
    )
