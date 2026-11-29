"""Submission checks: missing data and unverified evidence never imply safety."""
from copy import deepcopy
import pytest
from backend.workflow.models import ProjectCreate
from backend.workflow.store import Store, WorkflowError, code_hash, content_hash, digest
from backend.workflow.sources import questions, search_sources, verify_citations, pdf_path
from backend.workflow.readiness import inspect, approved
from backend.workflow.report import block, build_report

@pytest.fixture
def state(tmp_path):
    return Store(tmp_path / "records.sqlite3").create("reviewer", ProjectCreate(name="Synthetic", approval_policy="OWNER_ONLY"))["state"]

def items(state):
    return {item["id"]: item for item in inspect(state, 7, "reviewer")["items"]}

def test_missing_conditions_remain_questions_and_block_readiness(state):
    assert questions(state["environment"])
    result = inspect(state, 7, "reviewer")
    assert not result["ready"]
    assert result["target_version"] == 7
    assert result["scope"] == "SUBMISSION_COMPLETENESS_ONLY"
    assert items(state)["environment"]["status"] == "보완 필요"
    assert items(state)["provenance"]["status"] == "미확인"

@pytest.mark.parametrize("ids", [["invented"], ["known", "known"]])
def test_unknown_or_duplicate_citation_id_rejected(ids):
    with pytest.raises(WorkflowError) as error:
        verify_citations(ids, {"sources": [{"id": "known"}]})
    assert (error.value.status, error.value.code) == (422, "CITATION_NOT_IN_RETRIEVAL")

def test_retrieval_filters_private_projects_and_bad_hashes():
    text = "Synthetic evidence"
    hit = {"chunk_id": "known", "doc_id": "fixture", "source_path": "guide.md", "section": "binding", "text": text, "chunk_sha256": code_hash(text)}
    records = [hit, {**hit, "chunk_id": "private", "visibility": "project_private", "project_id": "other"}, {**hit, "chunk_id": "tampered", "chunk_sha256": "bad"}]
    result = search_sources("synthetic query", "mine", lambda question, k: records)
    assert [source["id"] for source in result["sources"]] == ["known"]
    assert result["sources"][0]["semantic_status"] == "UNKNOWN"
    verify_citations(["known"], result)
    assert pdf_path({"visibility": "project_private", "format": "pdf"}) is None

def test_id_membership_does_not_prove_semantics_or_source_edition(state):
    state["retrieval"] = {"id": "search-1", "sources": [{"id": "known", "title": "Synthetic", "edition": None, "section": "binding", "format": "md", "source_url": "https://example.com/guide"}]}
    state["proposal"] = {"citation_ids": ["known"], "environment_hash": digest(state["environment"]), "finding_hash": digest(None), "retrieval_id": "search-1"}
    assert items(state)["sources"]["status"] == "미확인"
    assert items(state)["semantic"]["status"] == "미확인"
    state["citation_reviews"] = [{"citation_id": "known", "proposal_hash": digest(state["proposal"]), "supports_claim": True}]
    assert items(state)["semantic"]["status"] == "확인 완료"
    assert items(state)["sources"]["status"] == "미확인"

@pytest.mark.parametrize("version,hash_value", [("old", code_hash("fixed")), ("fix-v1", code_hash("old"))])
def test_retest_target_mismatch_and_user_claims_do_not_pass(state, version, hash_value):
    state["actual"] = {"code_hash": code_hash("fixed"), "code_version": "fix-v1", "proposal_hash": "old", "claimed_status": "COMPLETED"}
    state["retests"] = [{"target_version": version, "target_hash": hash_value, "result": "PASSED", "provenance": "USER_PROVIDED_UNVERIFIED"}]
    assert items(state)["retest_target"]["status"] == "보완 필요"
    assert items(state)["completed"]["status"] == "보완 필요"
    assert items(state)["provenance"]["status"] == "미확인"
    assert not inspect(state, 7, "reviewer")["ready"]

def test_approval_becomes_stale_after_content_changes(state):
    state["approvals"] = [{"reviewer": "reviewer", "approved_at": "2026-01-01", "target_version": 7, "content_hash": content_hash(state), "note": "reviewed"}]
    assert approved(state)
    changed = deepcopy(state)
    changed["environment"]["constraints"] = "changed after approval"
    assert not approved(changed)
    assert len(changed["approvals"]) == 1

def test_report_contains_unknowns_exact_version_and_safe_fences(state):
    malicious = "```\n# injected heading\n<script>alert(1)</script>"
    state["finding"] = {"title": malicious}
    document, generated_at, result = build_report(state, "Synthetic", 7, "reviewer", 2)
    assert generated_at in document
    assert '"target_version": 7' in document
    assert '"report_version": 2' in document
    assert "NOT_PERFORMED" in document and "미확인" in document
    assert block(malicious).startswith("````\n")
    assert not result["ready"]
