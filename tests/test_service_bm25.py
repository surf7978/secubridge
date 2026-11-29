"""공식 형식 보존·기존 구현 재사용만 검사한다. 실제 모델은 호출하지 않는다."""
import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from backend.contracts import ComponentNotConfigured
from backend.rag.bm25 import BM25, load_chunks, ngram
from evals import retrievers

service = importlib.import_module("backend.rag.retrieve")


def row(cid, text, duplicate=None):
    return dict(chunk_id=cid, doc_id="official-doc", text=text, duplicate_of=duplicate,
                source_path="official.pdf", chunk_sha256="source-hash", page=2,
                page_spans=[{"page": 2, "start": 0, "end": len(text)}], ocr_low_conf=False)


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    rows = [row("sql", "SQL 삽입 매개변수"), row("xss", "XSS 출력 인코딩"),
            row("copy", "SQL 삽입 매개변수", "sql")]
    path = tmp_path / "chunks.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(service, "CHUNKS", path)
    service._index.cache_clear()
    yield path, rows
    service._index.cache_clear()


def test_existing_evaluator_keeps_shared_implementation(corpus, monkeypatch):
    assert retrievers.BM25 is BM25 and retrievers.ngram is ngram
    monkeypatch.setattr(retrievers, "CHUNKS", corpus[0])
    assert retrievers.load_chunks() == corpus[1][:2]


def test_search_preserves_official_fields_and_excludes_copies(corpus):
    hits = service.retrieve("SQL 삽입", k=1)
    assert [hit["chunk_id"] for hit in hits] == ["sql"]
    assert {key: hits[0][key] for key in corpus[1][0]} == corpus[1][0]
    assert hits[0]["score"] > 0 and hits[0]["retrieval_method"] == "bm25"
    assert service.retrieve("zzzzzz") == []


def test_returned_metadata_cannot_mutate_cached_corpus(corpus):
    service.retrieve("SQL")[0]["page_spans"][0]["page"] = 999
    assert service.retrieve("SQL")[0]["page_spans"][0]["page"] == 2


def test_file_change_rebuilds_index(corpus):
    assert service.retrieve("새단어") == []
    corpus[0].write_text(json.dumps(row("new", "새단어 검색")), encoding="utf-8")
    assert service.retrieve("새단어")[0]["chunk_id"] == "new"


@pytest.mark.parametrize("question,k", [(" ", 1), ("SQL", 0), ("SQL", True)])
def test_invalid_inputs_are_rejected(question, k):
    with pytest.raises(ValueError):
        service.retrieve(question, k=k)


def test_missing_or_invalid_corpus_is_not_success(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "CHUNKS", tmp_path / "missing.jsonl")
    with pytest.raises(ComponentNotConfigured):
        service.retrieve("SQL")
    for rows in ([], [row("same", "a"), row("same", "b")], [{"text": "missing ids"}]):
        path = tmp_path / "invalid.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        with pytest.raises(ValueError):
            load_chunks(path)


def test_existing_cli_still_imports_without_embedding():
    script = Path(retrievers.__file__)
    result = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=script.parent.parent,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert "베이스라인 검색기" in result.stdout
