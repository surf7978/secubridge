"""실측과 무관한 공통 형식. 모델·인증·DB 어댑터는 별도 연결한다."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from hashlib import sha256
from typing import Literal, get_args
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComponentNotConfigured(RuntimeError):
    def __init__(self, component: str):
        self.component = component
        self.code = "COMPONENT_NOT_CONFIGURED"
        super().__init__(self.code + ":" + component)


class Scope(Contract):
    user_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)


def scoped_thread_id(scope: Scope, thread_id: str) -> str:
    if not thread_id.strip():
        raise ValueError("THREAD_ID_REQUIRED")
    return sha256((scope.model_dump_json() + "\0" + thread_id).encode()).hexdigest()


class SourceDocument(Contract):
    doc_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    language: Literal["ko"] = "ko"
    source_url: str | None = None
    document_version: str | None = None
    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    visibility: Literal["public", "project_private"] = "public"
    project_id: str | None = None
    license_status: Literal["confirmed", "unknown", "restricted"] = "unknown"

    @model_validator(mode="after")
    def private_owner(self):
        if self.visibility == "project_private" and not self.project_id:
            raise ValueError("PRIVATE_PROJECT_REQUIRED")
        if self.collected_at.utcoffset() is None:
            raise ValueError("TIMEZONE_REQUIRED")
        return self


class CitationMetadata(Contract):
    document_title: str | None = None
    source_url: str | None = None
    page_start: int | None = Field(default=None, ge=1, strict=True)
    page_end: int | None = Field(default=None, ge=1, strict=True)

    @model_validator(mode="after")
    def ordered_page_range(self):
        if self.page_start is not None and self.page_end is not None and self.page_end < self.page_start:
            raise ValueError("CITATION_PAGE_RANGE_INVALID")
        return self


class Chunk(CitationMetadata):
    chunk_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_index: int | None = Field(default=None, ge=0)
    page_label: str | None = None
    document_version: str | None = None
    extraction_method: Literal["parser", "ocr", "vlm"] = "parser"
    review_status: Literal["unreviewed", "verified", "needs_review"] = "unreviewed"
    visibility: Literal["public", "project_private"] = "public"
    project_id: str | None = None

    @model_validator(mode="after")
    def check_span(self):
        if self.end - self.start != len(self.text):
            raise ValueError("CHUNK_SPAN_LENGTH_MISMATCH")
        if sha256(self.text.encode()).hexdigest() != self.text_sha256:
            raise ValueError("CHUNK_TEXT_HASH_MISMATCH")
        if self.visibility == "project_private" and not self.project_id:
            raise ValueError("PRIVATE_PROJECT_REQUIRED")
        return self


class ExtractionResult(Contract):
    doc_id: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    page_index: int | None = Field(default=None, ge=0)
    page_label: str | None = None
    extraction_method: Literal["parser", "ocr", "vlm"]
    transcription: str
    interpretation: str = ""
    uncertainties: list[str] = Field(default_factory=list)
    review_status: Literal["unreviewed", "needs_review"] = "unreviewed"
    actual_model: str | None = None
    cache_hit: bool = False


class RetrievalHit(Contract):
    chunk: Chunk
    rank: int = Field(ge=1)
    score: float | None = None
    retrieval_method: str = Field(min_length=1)


class Claim(Contract):
    text: str = Field(min_length=1)
    citation_ids: list[str] = Field(min_length=1)


class Draft(Contract):
    draft_id: str = Field(min_length=1)
    claims: list[Claim] = Field(min_length=1)
    retest_status: Literal["NOT_PERFORMED", "USER_PROVIDED_UNVERIFIED"] = "NOT_PERFORMED"


class WorkflowInput(Contract):
    question: str = Field(min_length=1, max_length=20000)
    scope: Scope
    thread_id: str = Field(min_length=1, max_length=128)
    image_refs: list[str] = Field(default_factory=list)


class RemediationRequest(Contract):
    project_id: str = Field(min_length=1, max_length=128)
    task: Literal["map_standard", "fix_plan", "recheck_items"]
    finding_text: str = Field(min_length=1, max_length=4000)
    code_snippet: str | None = Field(default=None, max_length=8000)
    code_analysis_required: bool = Field(
        default=False, strict=True,
        description="Require a non-empty code snippet for code-specific fix-plan requests.",
    )


class ApprovalRequest(Contract):
    project_id: str = Field(min_length=1, max_length=128)
    draft_id: str = Field(min_length=1, max_length=128)
    approved: bool = Field(strict=True)


class MemoryWriteRequest(Contract):
    kind: Literal["project_context", "answer_preference"]
    key: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=300)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def check_scope(self):
        if self.project_id == "*":
            raise ValueError("ACCOUNT_SCOPE_SERVER_MANAGED")
        if self.kind == "project_context" and self.project_id is None:
            raise ValueError("PROJECT_ID_REQUIRED")
        if self.kind == "answer_preference" and self.project_id is not None:
            raise ValueError("ANSWER_PREFERENCE_IS_ACCOUNT_SCOPED")
        return self


class MemoryItem(Contract):
    kind: Literal["project_context", "answer_preference"]
    key: str
    value: str
    updated_at: datetime


class MemoryListResponse(Contract):
    items: list[MemoryItem]


class CitationResponse(CitationMetadata):
    chunk_id: str
    doc_id: str
    page_index: int | None = None
    page_label: str | None = None
    document_version: str | None = None
    extraction_method: Literal["parser", "ocr", "vlm"]


class ClaimResponse(Contract):
    text: str
    citations: list[CitationResponse]


G4MultiAgentErrorCode = Literal[
    "G4_RETRIEVAL_HASH_MISMATCH",
    "G4_RETRIEVAL_SNAPSHOT_INVALID",
    "G4_SUBAGENT_INPUT_INVALID",
    "G4_SUBAGENT_OUTPUT_INVALID",
    "G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES",
    "G4_SUBAGENT_CITATION_NOT_READ",
    "G4_SUBAGENT_DEMO_RECORDING_REQUIRED",
    "G4_DUPLICATE_EVIDENCE_CHUNK_ID",
    "G4_EVIDENCE_REVIEW_EMPTY",
    "G4_REMEDIATION_REVIEW_EMPTY",
    "G4_ROUTE_INVALID",
    "G4_SUBAGENT_BUDGET_EXCEEDED",
    "G4_SUBAGENT_INVOCATION_FAILED",
    "G4_ORCHESTRATION_MODE_CONFLICT",
]
G4_MULTI_AGENT_ERROR_CODES = frozenset(get_args(G4MultiAgentErrorCode))


class SupervisorDecisionResponse(Contract):
    model_config = ConfigDict(extra="forbid", strict=True)

    task: Literal["map_standard", "fix_plan", "recheck_items"] | None
    reason: str = Field(min_length=1, max_length=1200)


def public_supervisor_decision(value: object) -> SupervisorDecisionResponse | None:
    if not isinstance(value, Mapping):
        return None
    try:
        return SupervisorDecisionResponse.model_validate(value)
    except (ValidationError, TypeError, ValueError):
        return None


def public_g4_error_type(value: object) -> G4MultiAgentErrorCode | None:
    if isinstance(value, str) and value in G4_MULTI_AGENT_ERROR_CODES:
        return value
    return None


class RemediationResponse(Contract):
    status: Literal["pending_approval", "no_result", "approved", "rejected"]
    execution_id: str
    draft_id: str | None = None
    claims: list[ClaimResponse] = Field(default_factory=list)
    failure_reason: str | None = None
    retrieval_hash: str | None = None
    deep_agent_status: str = "skipped"
    deep_agent_attempts: int = 0
    deep_agent_skip_reason: Literal["CODE_SNIPPET_MISSING"] | None = None
    multi_agent_status: Literal[
        "skipped", "running", "evidence_mapped", "success", "failed",
        "budget_exceeded", "invalid_output",
    ] = "skipped"
    multi_agent_error_type: G4MultiAgentErrorCode | None = None
    routing_decision: SupervisorDecisionResponse | None = None
    llm_attempts: int = 0
    mode: Literal["live", "demo"]
    demo_source: Literal["recorded", "extractive"] | None = None


class ApprovalDecision(Contract):
    approved: bool = Field(strict=True)
    draft_id: str
    reviewer_id: str | None = Field(default=None, min_length=1, max_length=128)


class ErrorResponse(Contract):
    code: str
    questions: list[str] | None = None
