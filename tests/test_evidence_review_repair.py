from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend.graph import llm_adapters
from backend.graph.retrieval import normalize_hits
from backend.graph.workflow_contracts import (
    EvidenceReview,
    fill_unreviewed_candidates,
    normalize_chunk_review_ids,
)


CANDIDATE_IDS = ["candidate-1", "candidate-2", "candidate-3"]


def _hits():
    hits = []
    for rank, chunk_id in enumerate(CANDIDATE_IDS, 1):
        text = f"Synthetic source text for {chunk_id}."
        hits.append({
            "chunk_id": chunk_id,
            "doc_id": f"synthetic-{chunk_id}",
            "source_sha256": "a" * 64,
            "text": text,
            "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
            "rank": rank,
            "score": 1.0,
            "retrieval_method": "synthetic",
        })
    return normalize_hits(hits)


def _review(chunk_ids, evidence_ids=("candidate-1",)):
    return EvidenceReview.model_validate({
        "sufficient": True,
        "reason": "Synthetic decision.",
        "chunk_reviews": [
            {
                "chunk_id": chunk_id,
                "support": "direct" if chunk_id in evidence_ids else "none",
                "reason": "Synthetic review.",
            }
            for chunk_id in chunk_ids
        ],
        "requirements": [{
            "requirement_id": "R1",
            "requirement": "Answer the question from the evidence.",
            "conditions": [],
            "support": "supported",
            "evidence_chunk_ids": list(evidence_ids),
            "reason": "Supported by the cited candidate.",
        }],
    })


def _grade(monkeypatch, review):
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "_invoke_structured", lambda *_args, **_kwargs: review)
    grader = llm_adapters.create_workflow_adapters()["evidence_grader"]
    return grader(
        question="Synthetic question",
        query="Synthetic question",
        task="map_standard",
        retrieval_hits=_hits(),
        runtime=SimpleNamespace(context={}),
    )


def test_missing_candidates_are_conservatively_filled(monkeypatch):
    result = _grade(monkeypatch, _review(["candidate-1"]))

    rows = {row["chunk_id"]: row for row in result["chunk_reviews"]}
    assert set(rows) == set(CANDIDATE_IDS)
    assert rows["candidate-1"]["support"] == "direct"
    assert rows["candidate-2"]["support"] == "none"
    assert rows["candidate-3"]["support"] == "none"
    assert rows["candidate-2"]["reason"] == "NOT_REVIEWED_BY_MODEL"
    assert result["sufficient"] is True


def test_fill_preserves_model_rows_and_appends_in_candidate_order():
    review = _review(["candidate-3", "candidate-1"])

    filled = fill_unreviewed_candidates(review, CANDIDATE_IDS)

    assert [row.chunk_id for row in filled.chunk_reviews] == [
        "candidate-3", "candidate-1", "candidate-2",
    ]
    assert filled.chunk_reviews[-1].support == "none"
    assert filled.chunk_reviews[-1].reason == "NOT_REVIEWED_BY_MODEL"


@pytest.mark.parametrize("suffix", [",reason:", ","])
def test_known_trailing_serialization_artifact_is_repaired_to_exact_candidate(suffix):
    raw = _review(CANDIDATE_IDS).model_dump(mode="json")
    raw["chunk_reviews"][0]["chunk_id"] = f"candidate-1{suffix}"
    review = EvidenceReview.model_validate(raw)

    repaired = normalize_chunk_review_ids(review, CANDIDATE_IDS)

    assert repaired.chunk_reviews[0].chunk_id == "candidate-1"
    assert repaired.answerable_ids(set(CANDIDATE_IDS)) == {"candidate-1"}


def test_unknown_chunk_id_suffix_is_not_repaired():
    raw = _review(CANDIDATE_IDS).model_dump(mode="json")
    raw["chunk_reviews"][0]["chunk_id"] = "candidate-1,other:"
    review = EvidenceReview.model_validate(raw)

    unchanged = normalize_chunk_review_ids(review, CANDIDATE_IDS)

    assert unchanged.chunk_reviews[0].chunk_id == "candidate-1,other:"
    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_CANDIDATES_MISMATCH"):
        unchanged.answerable_ids(set(CANDIDATE_IDS))


@pytest.mark.parametrize("chunk_ids", [
    ["candidate-1", "outside-candidate"],
    ["candidate-1", "candidate-1", "candidate-2", "candidate-3"],
])
def test_unknown_or_duplicate_candidate_ids_are_still_rejected(monkeypatch, chunk_ids):
    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_INVALID"):
        _grade(monkeypatch, _review(chunk_ids))


def test_requirement_cannot_cite_a_candidate_the_model_did_not_review(monkeypatch):
    review = _review(["candidate-1"], evidence_ids=("candidate-1", "candidate-2"))

    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_INVALID"):
        _grade(monkeypatch, review)


@pytest.mark.parametrize("invalid_support", ["weak", ["weak"]])
def test_invalid_support_and_missing_reasons_are_repaired_conservatively(invalid_support):
    raw = _review(CANDIDATE_IDS).model_dump(mode="json")
    raw["chunk_reviews"][1]["support"] = invalid_support
    del raw["chunk_reviews"][1]["reason"]
    del raw["requirements"][0]["reason"]

    review = EvidenceReview.model_validate(raw)

    assert review.chunk_reviews[1].support == "none"
    assert review.chunk_reviews[1].reason == "MODEL_SUPPORT_INVALID_AS_NONE"
    assert review.requirements[0].reason == "MODEL_REQUIREMENT_REASON_MISSING_OR_INVALID"
    assert review.answerable_ids(set(CANDIDATE_IDS)) == {"candidate-1"}


def test_repaired_invalid_support_cannot_be_used_as_requirement_evidence(monkeypatch):
    raw = _review(CANDIDATE_IDS, evidence_ids=("candidate-1", "candidate-2")).model_dump(mode="json")
    raw["chunk_reviews"][1]["support"] = "weak"
    review = EvidenceReview.model_validate(raw)

    with pytest.raises(ValueError, match="EVIDENCE_REVIEW_INVALID"):
        _grade(monkeypatch, review)


def test_complete_review_is_unchanged():
    review = _review(CANDIDATE_IDS)

    assert fill_unreviewed_candidates(review, CANDIDATE_IDS) is review
