"""공통 입력 형식의 경계 검증. 모델·DB·외부 서비스는 사용하지 않는다."""
from datetime import datetime, timezone
from hashlib import sha256

import pytest
from pydantic import ValidationError

from backend.contracts import (
    ApprovalDecision, Chunk, Draft, RemediationRequest, RemediationResponse,
    Scope, SourceDocument, public_g4_error_type, public_supervisor_decision,
    scoped_thread_id,
)


TEXT = "합성 문서"
HASH = sha256(TEXT.encode()).hexdigest()


def document(**updates):
    return dict(doc_id="synthetic-doc", title="합성 문서", source_sha256=HASH, **updates)


def chunk(**updates):
    data = dict(chunk_id="synthetic-chunk", doc_id="synthetic-doc", source_sha256=HASH,
                text=TEXT, start=0, end=len(TEXT), text_sha256=HASH)
    return data | updates


@pytest.mark.parametrize("model,data", [
    (Scope, dict(user_id="user-a", project_id="project-a")),
    (SourceDocument, document()),
    (ApprovalDecision, dict(approved=False, draft_id="draft-a")),
])
def test_unknown_fields_are_not_silently_accepted(model, data):
    with pytest.raises(ValidationError):
        model.model_validate(data | {"unexpected_instruction": "synthetic"})


def test_thread_keys_preserve_identity_and_separate_scopes():
    a = Scope(user_id="user-a", project_id="project-a")
    keys = {scoped_thread_id(a, "thread-a"), scoped_thread_id(a, "thread-b"),
            scoped_thread_id(Scope(user_id="user-b", project_id="project-a"), "thread-a"),
            scoped_thread_id(Scope(user_id="user-a", project_id="project-b"), "thread-a")}
    assert len(keys) == 4
    assert scoped_thread_id(a, "thread-a") == scoped_thread_id(a, "thread-a")
    with pytest.raises(ValueError, match="THREAD_ID_REQUIRED"):
        scoped_thread_id(a, " ")


@pytest.mark.parametrize("model,data", [(SourceDocument, document()), (Chunk, chunk())])
def test_private_evidence_requires_an_owner(model, data):
    private = data | {"visibility": "project_private"}
    with pytest.raises(ValidationError, match="PRIVATE_PROJECT_REQUIRED"):
        model.model_validate(private)
    assert model.model_validate(private | {"project_id": "project-a"}).project_id == "project-a"


def test_collection_timestamp_requires_timezone():
    with pytest.raises(ValidationError, match="TIMEZONE_REQUIRED"):
        SourceDocument(**document(collected_at=datetime(2026, 10, 28)))
    result = SourceDocument(**document(collected_at=datetime(2026, 10, 28, tzinfo=timezone.utc)))
    assert SourceDocument.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("updates,error", [
    ({"end": len(TEXT) + 1}, "CHUNK_SPAN_LENGTH_MISMATCH"),
    ({"text_sha256": "0" * 64}, "CHUNK_TEXT_HASH_MISMATCH"),
])
def test_inconsistent_chunk_provenance_is_rejected(updates, error):
    with pytest.raises(ValidationError, match=error):
        Chunk(**chunk(**updates))


@pytest.mark.parametrize("value", ["false", "true", 0, 1, None])
def test_approval_cannot_be_coerced_from_strings_or_numbers(value):
    with pytest.raises(ValidationError):
        ApprovalDecision(approved=value, draft_id="draft-a")
    assert ApprovalDecision(approved=False, draft_id="draft-a").approved is False


def test_code_analysis_requirement_defaults_off_and_requires_a_boolean():
    request = RemediationRequest(
        project_id="project-a", task="fix_plan", finding_text="synthetic finding",
    )
    assert request.code_analysis_required is False
    assert RemediationRequest(
        project_id="project-a", task="fix_plan", finding_text="synthetic finding",
        code_analysis_required=True,
    ).code_analysis_required is True
    for value in ("true", 1, None):
        with pytest.raises(ValidationError):
            RemediationRequest(
                project_id="project-a", task="fix_plan", finding_text="synthetic finding",
                code_analysis_required=value,
            )


def test_draft_cannot_claim_a_successful_retest():
    data = dict(draft_id="draft-a", claims=[{"text": "합성 초안", "citation_ids": ["source-a"]}])
    assert Draft(**data).retest_status == "NOT_PERFORMED"
    with pytest.raises(ValidationError):
        Draft(**data, retest_status="PASSED")


def test_remediation_response_accepts_bounded_supervisor_and_g4_diagnostics():
    response = RemediationResponse(
        status="no_result",
        execution_id="synthetic-execution",
        mode="live",
        routing_decision={
            "task": None,
            "reason": "요청과 일치하는 지원 태스크가 없어 보류했습니다.",
        },
        multi_agent_status="budget_exceeded",
        multi_agent_error_type="G4_SUBAGENT_BUDGET_EXCEEDED",
    )

    assert response.routing_decision.task is None
    assert response.multi_agent_error_type == "G4_SUBAGENT_BUDGET_EXCEEDED"
    assert "multi_agent_memo" not in response.model_dump()


@pytest.mark.parametrize("updates", [
    {"routing_decision": {"task": "admin", "reason": "invalid"}},
    {"routing_decision": {"task": "fix_plan", "reason": "x" * 1201}},
    {"multi_agent_error_type": "PRIVATE_EXCEPTION"},
])
def test_remediation_response_rejects_unbounded_diagnostics(updates):
    with pytest.raises(ValidationError):
        RemediationResponse(
            status="no_result",
            execution_id="synthetic-execution",
            mode="live",
            **updates,
        )


@pytest.mark.parametrize("bad_value", [
    None,
    "PRIVATE_EXCEPTION <script>",
    {"message": "PRIVATE_EXCEPTION"},
    7,
])
def test_public_g4_error_type_discards_values_outside_the_fixed_allowlist(bad_value):
    assert public_g4_error_type(bad_value) is None


def test_public_supervisor_decision_discards_invalid_state_and_preserves_valid_reason():
    assert public_supervisor_decision("not-a-mapping") is None
    assert public_supervisor_decision({"task": "admin", "reason": "invalid"}) is None
    decision = public_supervisor_decision({
        "task": "fix_plan",
        "reason": "요청된 조치안 검토를 위해 수정안 태스크를 선택했습니다.",
    })
    assert decision is not None
    assert decision.task == "fix_plan"
