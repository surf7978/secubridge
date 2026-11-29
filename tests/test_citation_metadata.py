"""공식 데이터 변경 없이 합성 근거의 정규화·HTTP 응답·호환성을 검증한다."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
import unicodedata

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from backend import main
from backend.auth import AuthenticatedPrincipal, current_principal
from backend.contracts import Chunk, CitationResponse, RetrievalHit
from backend.graph import retrieval
from backend.graph.deep_agent_eval import retrieval_hash


def legacy_hit():
    text = "synthetic evidence"
    return RetrievalHit(chunk=Chunk(chunk_id="fixture-chunk", doc_id="fixture-doc",
        source_sha256="b" * 64, text=text, start=0, end=len(text),
        text_sha256=sha256(text.encode()).hexdigest(), page_index=0),
        rank=1, score=1.0, retrieval_method="bm25").model_dump(mode="json")


@pytest.fixture
def evidence(monkeypatch):
    title = "공식_개발보안(2021).pdf"
    docs = {"fixture-doc": {"file_sha256": "b" * 64, "parser": "pdf", "edition": None,
            "source_path": unicodedata.normalize("NFD", "kisa/" + title),
            "source_url": "https://example.test/document"}}
    monkeypatch.setattr(retrieval, "_document_manifest", lambda: docs)
    monkeypatch.setattr(retrieval, "manifest_fingerprint", lambda: "a" * 64)
    raw = {"chunk_id": "fixture-chunk", "doc_id": "fixture-doc", "text": "synthetic evidence",
           "page": 181, "page_start": 181, "page_end": 182, "score": 1.0}
    return retrieval.normalize_hits([raw])[0], title


def test_citation_metadata_survives_existing_answer_http(evidence, monkeypatch):
    hit, title = evidence
    state = {"retrieval_hits": [hit], "__interrupt__": ["synthetic"],
             "draft": {"draft_id": "fixture-draft", "claims": [
                 {"text": "synthetic answer", "citation_ids": ["fixture-chunk"]}]}}
    closed = []
    pool = SimpleNamespace(close=lambda: closed.append(True))
    graph = SimpleNamespace(invoke=lambda *a, **kw: state)
    monkeypatch.setattr(main, "DEMO_MODE", False)
    monkeypatch.setenv("DEEP_AGENT_ENABLED", "false")
    monkeypatch.setattr(main, "create_workflow_runtime", lambda: (pool, graph))
    principal = AuthenticatedPrincipal(user_id="fixture-user", project_ids=frozenset({"fixture-project"}))
    monkeypatch.setitem(main.app.dependency_overrides, current_principal, lambda: principal)
    payload = {"project_id": "fixture-project", "task": "fix_plan", "finding_text": "synthetic"}
    with TestClient(main.app) as client:
        response = client.post("/v1/remediation/answer", json=payload)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "pending_approval" and result["llm_attempts"] == 0
    citation = result["claims"][0]["citations"][0]
    assert citation["chunk_id"] == "fixture-chunk" and citation["doc_id"] == "fixture-doc"
    assert citation["document_title"] == title
    assert citation["source_url"] == "https://example.test/document"
    assert (citation["page_start"], citation["page_end"], citation["page_index"]) == (181, 182, 181)
    assert citation["document_version"] is None
    assert closed == [True]


def test_legacy_checkpoint_metadata_and_hashes_stay_compatible(monkeypatch):
    hit = legacy_hit()
    monkeypatch.setattr(retrieval, "manifest_fingerprint", lambda: "a" * 64)
    assert retrieval.retrieval_snapshot_hash([hit]) == "a812160ebe5bf3b4a02bc5418798ab6fb0742a095a734c5465348c38531d5adb"
    assert retrieval_hash({"retrieval_hits": [hit]}) == "6020c2406522c4148e47652bb3d463e7bb45907d8af3171bea21a042a7fd9f71"
    for key in ["document_title", "source_url", "page_start", "page_end"]:
        hit["chunk"].pop(key)
    normalized = retrieval.normalize_hits([hit])[0]
    assert normalized["chunk"]["page_index"] == 0
    assert normalized["chunk"]["page_start"] is None
    assert retrieval.retrieval_snapshot_hash([normalized]) == "a812160ebe5bf3b4a02bc5418798ab6fb0742a095a734c5465348c38531d5adb"


@pytest.mark.parametrize("key,value", [("document_title", "other"),
    ("source_url", "https://example.test/other"), ("page_start", 182), ("page_end", 183)])
def test_citation_identity_changes_both_snapshot_hashes(evidence, key, value):
    hit, _ = evidence
    changed = deepcopy(hit)
    changed["chunk"][key] = value
    assert retrieval.retrieval_snapshot_hash([hit]) != retrieval.retrieval_snapshot_hash([changed])
    assert retrieval_hash({"retrieval_hits": [hit]}) != retrieval_hash({"retrieval_hits": [changed]})


@pytest.mark.parametrize("model", [Chunk, CitationResponse])
@pytest.mark.parametrize("value", [0, -1, True, "1"])
def test_invalid_source_page_numbers_are_not_coerced(model, value):
    data = legacy_hit()["chunk"] if model is Chunk else {
        "chunk_id": "fixture-chunk", "doc_id": "fixture-doc", "extraction_method": "parser"}
    with pytest.raises(ValidationError):
        model.model_validate({**data, "page_start": value})


@pytest.mark.parametrize("model", [Chunk, CitationResponse])
def test_reversed_source_page_range_is_rejected(model):
    data = legacy_hit()["chunk"] if model is Chunk else {
        "chunk_id": "fixture-chunk", "doc_id": "fixture-doc", "extraction_method": "parser"}
    with pytest.raises(ValidationError, match="CITATION_PAGE_RANGE_INVALID"):
        model.model_validate({**data, "page_start": 182, "page_end": 181})
