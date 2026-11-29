"""Bounded structured contracts for the G4 specialist agents."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

_BoundedText = Annotated[str, Field(min_length=1, max_length=1000)]
_ChunkId = Annotated[str, Field(min_length=1, max_length=256)]
_Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]

G4SubagentRole = Literal["standard_evidence", "remediation_recheck"]
# 서브에이전트별 허용 도구. 기준·근거는 공급된 후보만 받고 도구를 쓰지 않는다.
G4_SUBAGENT_TOOLS: dict[str, tuple[str, ...]] = {
    "standard_evidence": (),
    "remediation_recheck": ("read_candidate_chunk",),
}


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EvidenceRequirement(_Contract):
    statement: _BoundedText
    evidence_chunk_ids: list[_ChunkId] = Field(min_length=1, max_length=8)

    @field_validator("evidence_chunk_ids")
    @classmethod
    def evidence_ids_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("G4_DUPLICATE_EVIDENCE_CHUNK_ID")
        return value


class StandardEvidenceReview(_Contract):
    applicable_requirements: list[EvidenceRequirement] = Field(max_length=12)
    unconfirmed: list[_BoundedText] = Field(max_length=12)

    @model_validator(mode="after")
    def contains_a_result(self) -> StandardEvidenceReview:
        if not self.applicable_requirements and not self.unconfirmed:
            raise ValueError("G4_EVIDENCE_REVIEW_EMPTY")
        return self


class FixDirection(_Contract):
    recommendation: _BoundedText
    evidence_chunk_ids: list[_ChunkId] = Field(min_length=1, max_length=8)

    @field_validator("evidence_chunk_ids")
    @classmethod
    def evidence_ids_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("G4_DUPLICATE_EVIDENCE_CHUNK_ID")
        return value


class RetestItem(_Contract):
    check: _BoundedText
    evidence_chunk_ids: list[_ChunkId] = Field(min_length=1, max_length=8)

    @field_validator("evidence_chunk_ids")
    @classmethod
    def evidence_ids_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("G4_DUPLICATE_EVIDENCE_CHUNK_ID")
        return value


class RemediationRecheckReview(_Contract):
    code_specific_analysis_available: bool
    candidate_fixes: list[FixDirection] = Field(max_length=8)
    retest_items: list[RetestItem] = Field(max_length=12)
    unconfirmed: list[_BoundedText] = Field(max_length=12)

    @model_validator(mode="after")
    def contains_a_result(self) -> RemediationRecheckReview:
        if not self.candidate_fixes and not self.retest_items and not self.unconfirmed:
            raise ValueError("G4_REMEDIATION_REVIEW_EMPTY")
        return self


class GeneralRemediationRecheckReview(RemediationRecheckReview):
    """Restrict the specialist to evidence-based guidance when code is absent."""

    code_specific_analysis_available: bool = Field(json_schema_extra={"enum": [False]})

    @field_validator("code_specific_analysis_available")
    @classmethod
    def code_analysis_is_unavailable(cls, value: bool) -> bool:
        if value:
            raise ValueError("G4_CODE_ANALYSIS_WITHOUT_CODE")
        return value


class G4RouteDecision(_Contract):
    """G4 supervisor가 입력과 중간 결과를 보고 고른 서브에이전트 경로."""

    subagents: list[G4SubagentRole] = Field(min_length=1, max_length=2)
    reason: Literal["APPLICABLE_REQUIREMENTS_FOUND", "NO_APPLICABLE_REQUIREMENT"]
    remediation_mode: Literal["code_specific", "general"] | None

    @model_validator(mode="after")
    def route_is_consistent(self) -> G4RouteDecision:
        runs_remediation = "remediation_recheck" in self.subagents
        if self.subagents[0] != "standard_evidence" or len(set(self.subagents)) != len(self.subagents):
            raise ValueError("G4_ROUTE_INVALID")
        if runs_remediation != (self.reason == "APPLICABLE_REQUIREMENTS_FOUND"):
            raise ValueError("G4_ROUTE_INVALID")
        if runs_remediation != (self.remediation_mode is not None):
            raise ValueError("G4_ROUTE_INVALID")
        return self


class MultiAgentMemo(_Contract):
    retrieval_hash: _Sha256
    route: G4RouteDecision
    standard_evidence: StandardEvidenceReview
    remediation_recheck: RemediationRecheckReview | None = None

    @model_validator(mode="after")
    def memo_matches_route(self) -> MultiAgentMemo:
        ran = "remediation_recheck" in self.route.subagents
        if ran != (self.remediation_recheck is not None):
            raise ValueError("G4_ROUTE_INVALID")
        return self
