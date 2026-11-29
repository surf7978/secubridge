"""Only retrieved snapshots may be cited. A valid ID is not semantic validation."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from hashlib import sha256
from backend.rag.retrieve import retrieve, MANIFEST
from .store import code_hash, now, WorkflowError
from .policy import POLICY, value_at

CORPUS = Path(__file__).resolve().parents[2] / "data/corpus"


def safe_url(value):
    try:
        parsed = urlsplit(value or "")
        return value if parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:
        return None


def pdf_path(source):
    if source.get("visibility") != "public" or source.get("format") != "pdf":
        return None
    path = (CORPUS / source["source_path"]).resolve()
    if not path.is_relative_to(CORPUS.resolve()) or not path.is_file():
        return None
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            return None
    if not source.get("file_hash") or sha256(path.read_bytes()).hexdigest() != source["file_hash"]:
        return None
    return path


def search_sources(question, project_id, retriever=None):
    manifest = {}
    if MANIFEST.is_file():
        with MANIFEST.open(encoding="utf-8") as handle:
            manifest = {r["doc_id"]: r for r in map(json.loads, handle)}
    hits = (retriever or retrieve)(question, k=5)
    sources = []
    for row in hits[:5]:
        private = row.get("visibility") == "project_private"
        if private and row.get("project_id") != project_id:
            continue
        text = row.get("text", "")
        if not text or code_hash(text) != row.get("chunk_sha256"):
            continue
        meta = manifest.get(row["doc_id"], {})
        path = row.get("source_path", "")
        source = {"id": row["chunk_id"], "doc_id": row["doc_id"], "title": meta.get("title") or Path(path).name,
                  "edition": meta.get("edition"), "section": row.get("section"),
                  "page": row.get("page_start") or row.get("page"), "format": Path(path).suffix.lower().lstrip("."),
                  "quote": text, "quote_hash": code_hash(text), "source_path": path,
                  "source_url": None if private else safe_url(meta.get("source_url")),
                  "visibility": "project_private" if private else "public", "id_status": "EXISTS_IN_RETRIEVAL",
                  "semantic_status": "UNKNOWN", "file_hash": meta.get("file_sha256"), "pdf_available": False}
        source["pdf_available"] = pdf_path(source) is not None
        sources.append(source)
    return {"id": uuid4().hex, "searched_at": now(), "method": "bm25", "sources": sources}


def verify_citations(ids, retrieval):
    allowed = {s["id"] for s in (retrieval or {}).get("sources", [])}
    if len(ids) != len(set(ids)) or not set(ids).issubset(allowed):
        raise WorkflowError(422, "CITATION_NOT_IN_RETRIEVAL")


def questions(environment, finding=None):
    uncertain = ("", "unknown", "미확인", "모름", "?")
    result = [question for path, question in POLICY["environment_questions"].items()
              if str(value_at(environment, path) or "").strip().lower() in uncertain]
    if finding:
        for key, question in POLICY["finding_questions"].items():
            if key == "identifier_policy" and finding.get("binding_context") != "IDENTIFIER":
                continue
            if str(finding.get(key) or "").strip().lower() in uncertain:
                result.append(question)
    return result
