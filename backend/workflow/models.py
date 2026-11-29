from typing import Literal
from pydantic import Field, field_validator
from backend.contracts import Contract


class WorkflowModel(Contract):
    @field_validator("*")
    @classmethod
    def nonblank(cls, value, info):
        optional = {"security_requirements", "constraints", "standard_document", "standard_edition", "unknowns", "parameter_type", "identifier_policy"}
        if isinstance(value, str) and info.field_name not in optional and not value.strip():
            raise ValueError("NONBLANK_REQUIRED")
        return value


class Environment(WorkflowModel):
    technologies: dict[str, str] = Field(default_factory=dict, max_length=12)
    security_requirements: str = Field(default="", max_length=8000)
    constraints: str = Field(default="", max_length=8000)
    standard_document: str = Field(default="", max_length=500)
    standard_edition: str = Field(default="", max_length=200)


class ProjectCreate(WorkflowModel):
    name: str = Field(min_length=1, max_length=120)
    approval_policy: Literal["OWNER_ONLY", "TEAM_REVIEW"]
    environment: Environment = Field(default_factory=Environment)


class Finding(WorkflowModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=8000)
    before_code: str = Field(min_length=1, max_length=60000)
    code_version: str = Field(min_length=1, max_length=120)
    binding_context: Literal["UNKNOWN", "VALUE", "IDENTIFIER"] = "UNKNOWN"
    parameter_type: str = Field(default="", max_length=500)
    identifier_policy: str = Field(default="", max_length=4000)
    kind: Literal["JAVA_MYBATIS_SQL_INJECTION"] = "JAVA_MYBATIS_SQL_INJECTION"


class Proposal(WorkflowModel):
    reason: str = Field(min_length=1, max_length=8000)
    conditions: str = Field(min_length=1, max_length=8000)
    after_code: str = Field(min_length=1, max_length=60000)
    citation_ids: list[str] = Field(default_factory=list, max_length=10)
    application_reason: str = Field(min_length=1, max_length=8000)
    retest_items: str = Field(min_length=1, max_length=8000)
    unknowns: str = Field(default="", max_length=8000)


class ActualFix(WorkflowModel):
    code: str = Field(min_length=1, max_length=60000)
    code_version: str = Field(min_length=1, max_length=120)
    change_summary: str = Field(min_length=1, max_length=8000)
    claimed_status: Literal["IN_PROGRESS", "COMPLETED"] = "IN_PROGRESS"


class Retest(WorkflowModel):
    target_version: str = Field(min_length=1, max_length=120)
    target_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    performed_at: str = Field(min_length=1, max_length=50)
    performed_by: str = Field(min_length=1, max_length=200)
    tool: str = Field(min_length=1, max_length=200)
    tool_version: str = Field(min_length=1, max_length=200)
    result: Literal["PASSED", "FAILED", "UNKNOWN"]
    summary: str = Field(min_length=1, max_length=8000)
    filename: str = Field(min_length=1, max_length=240)
    content_base64: str = Field(min_length=1, max_length=1400000)


class CitationReview(WorkflowModel):
    citation_id: str = Field(min_length=1, max_length=200)
    supports_claim: bool = Field(strict=True)
    rationale: str = Field(min_length=1, max_length=4000)


class Approval(WorkflowModel):
    note: str = Field(min_length=1, max_length=4000)


class ActionRequest(Contract):
    expected_version: int = Field(ge=1, strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,100}$")
    data: dict = Field(default_factory=dict)
