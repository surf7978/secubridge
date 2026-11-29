"""근거 판정 모델이 일부 후보를 chunk_reviews에서 빠뜨릴 때의 처리.

빠진 후보만 support="none"으로 채워 계약을 통과시키고, 후보 밖·중복 ID와
선택되지 않은 근거 인용은 지금처럼 EVIDENCE_REVIEW_INVALID로 거절한다.
"""
from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend.graph import llm_adapters
from backend.graph.retrieval import normalize_hits
from backend.graph.workflow_contracts import EvidenceReview, fill_unreviewed_candidates

CANDS = ["c1", "c2", "c3"]


def _hits():
    rows = []
    for rank, cid in enumerate(CANDS, 1):
        text = f"synthetic evidence text {cid}"
        rows.append({
            "chunk_id": cid, "doc_id": f"synthetic-{cid}", "source_sha256": "a" * 64,
            "text": text, "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
            "rank": rank, "score": 1.0, "retrieval_method": "synthetic",
        })
    return normalize_hits(rows)


def _review(chunk_ids, evidence=("c1",), support="direct"):
    return EvidenceReview.model_validate({
        "sufficient": True,
        "reason": "ok",
        "chunk_reviews": [
            {"chunk_id": cid, "support": support if cid in evidence else "none", "reason": "r"}
            for cid in chunk_ids
        ],
        "requirements": [{
            "requirement_id": "R1", "requirement": "q", "conditions": [],
            "support": "supported", "evidence_chunk_ids": list(evidence), "reason": "r",
        }],
    })


def _grade(monkeypatch, review):
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "_invoke_structured", lambda *_a, **_k: review)
    grader = llm_adapters.create_workflow_adapters()["evidence_grader"]
    return grader(question="q", query="q", task="map_standard",
                  retrieval_hits=_hits(), runtime=SimpleNamespace(context={}))


def test_missing_candidates_are_filled_as_none(monkeypatch):
    out = _grade(monkeypatch, _review(["c1"]))
    reviews = {row["chunk_id"]: row["support"] for row in out["chunk_reviews"]}
    assert reviews == {"c1": "direct", "c2": "none", "c3": "none"}
    assert out["sufficient"] is True


def test_filled_review_keeps_candidate_order_and_marks_reason():
    filled = fill_unreviewed_candidates(_review(["c3", "c1"]), CANDS)
    assert [row.chunk_id for row in filled.chunk_reviews] == ["c3", "c1", "c2"]
    assert filled.chunk_reviews[-1].reason == "NOT_REVIEWED_BY_MODEL"


@pytest.mark.parametrize("chunk_ids", [["c1", "outside"], ["c1", "c1", "c2", "c3"]])
def test_outside_or_duplicate_ids_still_rejected(monkeypatch, chunk_ids):
    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_INVALID"):
        _grade(monkeypatch, _review(chunk_ids))


def test_citing_an_unreviewed_candidate_is_still_rejected(monkeypatch):
    # 모델이 c2를 검토하지 않았는데 근거로 인용하면 c2는 none으로 채워져 선택되지 않으므로 거절된다.
    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_INVALID"):
        _grade(monkeypatch, _review(["c1"], evidence=("c1", "c2")))


def test_complete_review_is_unchanged():
    review = _review(CANDS)
    assert fill_unreviewed_candidates(review, CANDS) is review
