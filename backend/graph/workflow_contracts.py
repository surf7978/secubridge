"""Shared model decisions consumed by the root workflow and its adapters."""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TaskDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    task: Literal["map_standard", "fix_plan", "recheck_items"] | None
    reason: Annotated[str, Field(min_length=1, max_length=1200)]


class ChunkReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    chunk_id: Annotated[str, Field(min_length=1, max_length=256)]
    support: Literal["direct", "partial", "none"]
    reason: Annotated[str, Field(min_length=1, max_length=1200)]


class RequirementReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    requirement_id: Annotated[str, Field(min_length=1, max_length=64)]
    requirement: Annotated[str, Field(min_length=1, max_length=1200)]
    conditions: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=12)
    support: Literal["supported", "partial", "unsupported"]
    evidence_chunk_ids: list[Annotated[str, Field(min_length=1, max_length=256)]] = Field(max_length=12)
    reason: Annotated[str, Field(min_length=1, max_length=1200)]


class EvidenceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sufficient: bool
    reason: Annotated[str, Field(max_length=500)]
    chunk_reviews: list[ChunkReview]
    requirements: list[RequirementReview] = Field(min_length=1, max_length=16)

    @model_validator(mode="before")
    @classmethod
    def repair_non_supporting_output_fields(cls, value: Any) -> Any:
        """Conservatively normalize non-semantic omissions from model output.

        Missing explanations are replaced with audit markers. An unknown chunk support
        label is downgraded to none; requirements citing that chunk still fail the
        normal candidate/support invariants.
        """
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        top_reason = normalized.get("reason")
        if not isinstance(top_reason, str) or not top_reason.strip() or len(top_reason) > 500:
            normalized["reason"] = "MODEL_REVIEW_REASON_MISSING_OR_INVALID"

        raw_reviews = normalized.get("chunk_reviews", [])
        if "chunk_reviews" not in normalized:
            normalized["chunk_reviews"] = []
        if isinstance(raw_reviews, list):
            chunk_reviews = []
            for row in raw_reviews:
                if not isinstance(row, dict):
                    chunk_reviews.append(row)
                    continue
                repaired = dict(row)
                support = repaired.get("support")
                if not isinstance(support, str) or support not in {"direct", "partial", "none"}:
                    repaired["support"] = "none"
                    repaired["reason"] = "MODEL_SUPPORT_INVALID_AS_NONE"
                else:
                    reason = repaired.get("reason")
                    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1200:
                        repaired["reason"] = "MODEL_CHUNK_REASON_MISSING_OR_INVALID"
                chunk_reviews.append(repaired)
            normalized["chunk_reviews"] = chunk_reviews

        requirements = normalized.get("requirements")
        if isinstance(requirements, list):
            repaired_requirements = []
            for row in requirements:
                if not isinstance(row, dict):
                    repaired_requirements.append(row)
                    continue
                repaired = dict(row)
                reason = repaired.get("reason")
                if not isinstance(reason, str) or not reason.strip() or len(reason) > 1200:
                    repaired["reason"] = "MODEL_REQUIREMENT_REASON_MISSING_OR_INVALID"
                repaired_requirements.append(repaired)
            normalized["requirements"] = repaired_requirements
        return normalized

    def selected_ids(self, candidates: set[str]) -> set[str]:
        ids = [row.chunk_id for row in self.chunk_reviews]
        if len(ids) != len(set(ids)) or set(ids) != candidates:
            raise ValueError("EVIDENCE_REVIEW_CANDIDATES_MISMATCH")
        selected = {row.chunk_id for row in self.chunk_reviews if row.support != "none"}
        if self.sufficient and not selected:
            raise ValueError("EVIDENCE_REVIEW_SUFFICIENT_WITHOUT_SUPPORT")
        return selected

    def answerable_ids(self, candidates: set[str]) -> set[str]:
        """Return only candidate IDs explicitly tied to answerable question requirements."""
        selected = self.selected_ids(candidates)
        requirement_ids = [row.requirement_id for row in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("ANSWER_REQUIREMENT_ID_DUPLICATE")

        answerable: set[str] = set()
        for requirement in self.requirements:
            evidence_ids = requirement.evidence_chunk_ids
            if len(evidence_ids) != len(set(evidence_ids)):
                raise ValueError("ANSWER_REQUIREMENT_EVIDENCE_DUPLICATE")
            if not set(evidence_ids).issubset(candidates):
                raise ValueError("ANSWER_REQUIREMENT_CITATION_OUTSIDE_CANDIDATES")
            if requirement.support == "unsupported":
                if evidence_ids:
                    raise ValueError("UNSUPPORTED_REQUIREMENT_HAS_EVIDENCE")
                continue
            if not evidence_ids:
                raise ValueError("SUPPORTED_REQUIREMENT_WITHOUT_EVIDENCE")
            if not set(evidence_ids).issubset(selected):
                raise ValueError("ANSWER_REQUIREMENT_CITATION_NOT_SELECTED")
            answerable.update(evidence_ids)

        if self.sufficient is not bool(answerable):
            raise ValueError("EVIDENCE_SUFFICIENCY_REQUIREMENT_MISMATCH")
        return answerable


def fill_unreviewed_candidates(
    review: EvidenceReview, candidate_ids: list[str],
) -> EvidenceReview:
    """Treat omitted candidates as unreviewed, never as supporting evidence.

    An incomplete list is recoverable only when every returned ID is a unique member
    of the actual candidate set. Unknown and duplicate IDs remain invalid. Omitted
    candidates receive support="none" so requirements cannot cite them.
    """
    candidate_order = list(dict.fromkeys(candidate_ids))
    candidate_set = set(candidate_order)
    reviewed_ids = [row.chunk_id for row in review.chunk_reviews]
    reviewed_set = set(reviewed_ids)
    if len(reviewed_ids) != len(reviewed_set) or not reviewed_set.issubset(candidate_set):
        return review

    missing_ids = [chunk_id for chunk_id in candidate_order if chunk_id not in reviewed_set]
    if not missing_ids:
        return review

    return review.model_copy(update={
        "chunk_reviews": [
            *review.chunk_reviews,
            *(
                ChunkReview(
                    chunk_id=chunk_id,
                    support="none",
                    reason="NOT_REVIEWED_BY_MODEL",
                )
                for chunk_id in missing_ids
            ),
        ],
    })


def normalize_chunk_review_ids(
    review: EvidenceReview, candidate_ids: list[str],
) -> EvidenceReview:
    """Repair only known trailing serialization artifacts on a candidate ID.

    This accommodates a structured-output serialization artifact without accepting
    arbitrary IDs: a `,reason:` suffix or one trailing comma is removed only when
    the resulting value exactly matches one supplied candidate. Unknown IDs and
    duplicates remain invalid in ``answerable_ids``.
    """
    candidate_set = set(candidate_ids)
    repaired_rows = []
    changed = False
    for row in review.chunk_reviews:
        chunk_id = row.chunk_id
        if chunk_id not in candidate_set:
            for suffix in (",reason:", ","):
                if chunk_id.endswith(suffix):
                    expected_id = chunk_id[:-len(suffix)]
                    if expected_id in candidate_set:
                        row = row.model_copy(update={"chunk_id": expected_id})
                        changed = True
                    break
        repaired_rows.append(row)
    if not changed:
        return review
    return review.model_copy(update={"chunk_reviews": repaired_rows})
