"""Normalize retrieval results and fingerprint the evidence snapshot."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path, PurePosixPath
import unicodedata
from typing import Any

from pydantic import ValidationError

from backend.contracts import Chunk, CitationMetadata, RetrievalHit

RETRIEVAL_TOP_K = 5


@lru_cache(maxsize=2)
def _manifest_rows(path: str, mtime_ns: int, size: int) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    try:
        with Path(path).open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and isinstance(row.get("doc_id"), str):
                    rows[row["doc_id"]] = row
    except (OSError, UnicodeError, ValueError):
        return {}
    return rows


def _document_manifest() -> dict[str, dict[str, Any]]:
    try:
        from backend.rag.retrieve import MANIFEST

        stamp = MANIFEST.stat()
        return _manifest_rows(str(MANIFEST.resolve()), stamp.st_mtime_ns, stamp.st_size)
    except (ImportError, OSError):
        return {}


def manifest_fingerprint() -> str | None:
    try:
        from backend.rag.retrieve import MANIFEST
        from backend.services.artifact_identity import sha256_utf8_lf

        return sha256_utf8_lf(MANIFEST)
    except (ImportError, OSError, UnicodeError):
        return None


def _retrieval_hit(
    raw: Mapping[str, Any] | RetrievalHit,
    index: int,
    documents: Mapping[str, Mapping[str, Any]],
) -> RetrievalHit:
    if isinstance(raw, RetrievalHit):
        if raw.score is not None:
            try:
                if not isfinite(raw.score):
                    return raw.model_copy(update={"score": None})
            except OverflowError:
                return raw.model_copy(update={"score": None})
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError("RETRIEVAL_HIT_INVALID")
    if isinstance(raw.get("chunk"), Mapping):
        try:
            return RetrievalHit.model_validate(raw)
        except ValidationError as exc:
            raise ValueError("RETRIEVAL_HIT_CONTRACT_INVALID") from exc

    text = raw.get("text")
    doc_id = raw.get("doc_id")
    chunk_id = raw.get("chunk_id")
    if not all(isinstance(value, str) and value.strip()
               for value in (text, doc_id, chunk_id)):
        raise ValueError("RETRIEVAL_HIT_FIELDS_MISSING")

    manifest = documents.get(doc_id, {})
    source_hash = raw.get("source_sha256") or raw.get("file_sha256") or manifest.get("file_sha256")
    if not isinstance(source_hash, str) or len(source_hash) != 64:
        raise ValueError("SOURCE_HASH_NOT_IN_MANIFEST")

    text_hash = sha256(text.encode("utf-8")).hexdigest()
    reported_text_hash = raw.get("text_sha256") or raw.get("chunk_sha256")
    if reported_text_hash is not None and reported_text_hash != text_hash:
        raise ValueError("CHUNK_TEXT_HASH_MISMATCH")

    page = raw.get("page_index", raw.get("page"))
    if type(page) is not int or page < 0:
        page = None
    parser = str(raw.get("extraction_method") or manifest.get("parser") or "parser").lower()
    extraction_method = "ocr" if raw.get("ocr") is True or "ocr" in parser else (
        parser if parser in {"parser", "ocr", "vlm"} else "parser"
    )
    title = raw.get("document_title") or manifest.get("title")
    source_path = raw.get("source_path") or manifest.get("source_path")
    if not title and isinstance(source_path, str):
        title = unicodedata.normalize("NFC", PurePosixPath(source_path.replace("\\", "/")).name) or None
    chunk = Chunk(
        document_title=title,
        source_url=raw.get("source_url") or manifest.get("source_url"),
        page_start=raw.get("page_start"),
        page_end=raw.get("page_end"),
        chunk_id=chunk_id,
        doc_id=doc_id,
        source_sha256=source_hash,
        text=text,
        start=0,
        end=len(text),
        text_sha256=text_hash,
        page_index=page,
        page_label=raw.get("page_label"),
        document_version=(raw.get("document_version") or raw.get("edition")
                          or manifest.get("edition")),
        extraction_method=extraction_method,
        review_status=raw.get("review_status", "unreviewed"),
        visibility=raw.get("visibility", "public"),
        project_id=raw.get("project_id"),
    )
    rank = raw.get("rank", index + 1)
    score = raw.get("score")
    if type(rank) is not int or rank < 1:
        raise ValueError("RETRIEVAL_RANK_INVALID")
    try:
        valid_score = type(score) in (int, float) and isfinite(score)
    except OverflowError:
        valid_score = False
    if not valid_score:
        score = None
    return RetrievalHit(
        chunk=chunk,
        rank=rank,
        score=score,
        retrieval_method=str(raw.get("retrieval_method") or "bm25"),
    )


def normalize_hits(raw_hits: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_hits, Sequence) or isinstance(raw_hits, (str, bytes)):
        raise ValueError("RETRIEVAL_RESULT_INVALID")
    if len(raw_hits) > RETRIEVAL_TOP_K:
        raise ValueError("RETRIEVAL_RESULT_TOO_LARGE")
    documents = _document_manifest()
    hits = [_retrieval_hit(row, index, documents).model_dump(mode="json")
            for index, row in enumerate(raw_hits)]
    ids = [row["chunk"]["chunk_id"] for row in hits]
    if len(ids) != len(set(ids)):
        raise ValueError("DUPLICATE_RETRIEVAL_CHUNK_ID")
    return hits


def retrieval_snapshot_hash(hits: Sequence[Mapping[str, Any]]) -> str:
    """Hash candidate identity, ordering, text hashes, citation metadata and search settings."""
    snapshot = {
        "corpus_manifest_sha256": manifest_fingerprint(),
        "top_k": RETRIEVAL_TOP_K,
        "hits": [
            {
                "chunk_id": hit["chunk"]["chunk_id"],
                "rank": hit["rank"],
                "score": hit["score"],
                "retrieval_method": hit["retrieval_method"],
                "doc_id": hit["chunk"]["doc_id"],
                "text_sha256": hit["chunk"]["text_sha256"],
                "source_sha256": hit["chunk"]["source_sha256"],
                "page_index": hit["chunk"]["page_index"],
                "page_label": hit["chunk"]["page_label"],
                "document_version": hit["chunk"]["document_version"],
                "extraction_method": hit["chunk"]["extraction_method"],
                "review_status": hit["chunk"]["review_status"],
                "visibility": hit["chunk"]["visibility"],
                "project_id": hit["chunk"]["project_id"],
                **{key: hit["chunk"][key] for key in CitationMetadata.model_fields
                   if hit["chunk"].get(key) is not None},
            }
            for hit in hits
        ],
    }
    return sha256(json.dumps(
        snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("utf-8")).hexdigest()
