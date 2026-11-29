from hashlib import sha256

import pytest
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from backend.contracts import Scope
from backend.graph import llm_adapters
from backend.graph.build import build_graph
from backend.graph.retrieval import normalize_hits
from backend.services.langfuse_service import suppress_workflow_content


CHUNK_ID = "synthetic-verifier-c00001"


def _hits():
    text = "Use a PreparedStatement parameter for each SQL input value."
    return normalize_hits([{
        "chunk_id": CHUNK_ID,
        "doc_id": "synthetic-verifier",
        "source_sha256": "a" * 64,
        "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1,
        "score": 1.0,
        "retrieval_method": "synthetic",
    }])


def _invoke_graph(monkeypatch, outputs, *, task="fix_plan"):
    remaining_outputs = iter(outputs)

    def invoke_structured(schema, *, prompt_name, **_kwargs):
        assert prompt_name == "verify"
        return schema.model_validate(next(remaining_outputs))

    monkeypatch.setattr(llm_adapters, "_invoke_structured", invoke_structured)
    verifier = llm_adapters.create_workflow_adapters()["verifier"]
    hits = _hits()
    writer_calls = []
    approval_calls = []

    def writer(_state, *, runtime, analysis_memo=None, verification_feedback=None):
        writer_calls.append(verification_feedback)
        claim = (
            # RF-03 원문 대조 보정에 걸리지 않도록 원문과 겹치지 않는 문장을 쓴다.
            "Fixture draft wording kept apart from the cited text."
            if len(writer_calls) == 1 else
            "Use a PreparedStatement parameter for the SQL input."
        )
        return {
            "draft_id": f"synthetic-draft-{len(writer_calls)}",
            "claims": [{"text": claim, "citation_ids": [CHUNK_ID]}],
        }

    def unexpected(*_args, **_kwargs):
        pytest.fail("unexpected workflow route")

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=lambda _question, *, k: hits[:k],
        checkpointer=MemorySaver(),
        evidence_grader=lambda **_kwargs: {"sufficient": True},
        query_rewriter=unexpected,
        standard_mapping_agent=writer if task == "map_standard" else unexpected,
        fix_plan_agent=writer if task == "fix_plan" else unexpected,
        recheck_agent=writer if task == "recheck_items" else unexpected,
        verifier=verifier,
        approval_recorder=lambda *_args: approval_calls.append(True),
        standard_evidence_agent=unexpected,
        remediation_recheck_agent=unexpected,
    )
    scope = Scope(user_id="synthetic-user", project_id="synthetic-project")
    result = graph.invoke(
        {
            "task": task,
            "question": "How should Java SQL input values be handled?",
            "code_snippet": "String sql = query + input;",
            "scope": scope.model_dump(),
        },
        config={"configurable": {"thread_id": "verifier-output-contract"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": False},
    )
    return result, writer_calls, approval_calls


@pytest.mark.parametrize("reason_length", [848, 1_200])
def test_verifier_preserves_long_reason_in_revision_feedback(monkeypatch, reason_length):
    long_reason = "r" * reason_length
    result, writer_calls, approval_calls = _invoke_graph(
        monkeypatch,
        [
            {"valid": False, "reason": long_reason},
            {"valid": True, "reason": "VERIFIED"},
        ],
    )

    assert len(writer_calls) == 2
    assert writer_calls[1] == {"valid": False, "reason": long_reason}
    assert result.get("__interrupt__")
    assert approval_calls == []


@pytest.mark.parametrize(("issues", "expected"), [
    ([
        {"kind": "citation_mismatch", "claim_number": 1, "citation_number": 1},
        {"kind": "missing_requirement", "requirement": "remediation"},
        {"kind": "unsupported_claim", "claim_number": 8},
        {"kind": "citation_mismatch", "claim_number": 1, "citation_number": 8},
    ], [
        {"kind": "citation_mismatch", "claim_number": 1, "citation_ref": CHUNK_ID},
        {"kind": "missing_requirement", "requirement": "remediation"},
    ]),
    ([{"kind": "DO_NOT_EXPORT"}], []),
    ([], []),
])
def test_verifier_records_safe_failure_diagnostics_in_memory_mode(monkeypatch, recorder, issues, expected):
    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", "1")
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    reason = "PRIVATE_MEMORY_DERIVED_REASON"
    with suppress_workflow_content(True):
        result, writer_calls, _ = _invoke_graph(monkeypatch, [
            {"valid": False, "reason": reason, "issues": issues},
            {"valid": True, "reason": "VERIFIED"},
        ])

    assert result.get("__interrupt__")
    feedback = {"valid": False, "reason": reason}
    if expected:
        feedback["issues"] = expected
    assert writer_calls[1] == feedback
    outputs = [entry["output"] for event, entry in recorder if event == "update"
               and entry.get("output", {}).get("node_name") == "verify_draft"]
    output = next(row for row in outputs if row.get("decision_outcome") == "rejected")
    assert output["verification_diagnostic_status"] == ("recorded" if expected else "unavailable")
    assert output.get("verification_issues", []) == expected
    accepted = next(row for row in outputs if row.get("decision_outcome") == "accepted")
    assert "verification_issues" not in accepted
    assert "DO_NOT_EXPORT" not in repr(recorder)
    assert reason not in repr(recorder)


@pytest.mark.parametrize("task", ["map_standard", "fix_plan", "recheck_items"])
def test_shared_revision_uses_claim_positions_without_repeating_search(monkeypatch, task):
    issue = {"kind": "unsupported_claim", "claim_number": 1}
    result, writer_calls, approval_calls = _invoke_graph(monkeypatch, [
        {"valid": False, "reason": "Fixture issue", "issues": [issue]},
        {"valid": True, "reason": "Verified"},
    ], task=task)
    assert writer_calls == [{}, {"valid": False, "reason": "Fixture issue", "issues": [issue]}]
    assert result["retrieval_attempts"] == 1
    assert result["verification_retry_count"] == 1
    assert result.get("__interrupt__")
    assert approval_calls == []


def test_revision_model_receives_previous_claims_with_structured_feedback(monkeypatch):
    from types import SimpleNamespace

    prior = [{"text": "Previous assertion", "citation_ids": [CHUNK_ID]}]
    issue = {"kind": "unsupported_claim", "claim_number": 1}

    def invoke_structured(schema, *, prompt_name, payload, **_kwargs):
        assert prompt_name == "map_standard"
        assert payload["previous_draft_claims"] == prior
        assert payload["verification_feedback"]["issues"] == [issue]
        return schema.model_validate({
            "claims": [{"text": "Revised assertion", "citation_ids": [CHUNK_ID]}],
        })

    monkeypatch.setattr(llm_adapters, "_invoke_structured", invoke_structured)
    writer = llm_adapters.create_workflow_adapters()["standard_mapping_agent"]
    draft = writer(
        {"task": "map_standard", "question": "Fixture request",
         "retrieval_hits": _hits(), "draft": {"claims": prior}},
        runtime=SimpleNamespace(context={}),
        verification_feedback={"valid": False, "reason": "Fixture issue", "issues": [issue]},
    )
    assert draft.claims[0].text == "Revised assertion"


@pytest.mark.parametrize(("payload", "failure"), [
    ({"claims": [{"text": "Fixture claim", "citation_ids": ["outside"]}]}, "CITATION_OUTSIDE_CANDIDATES"),
    ({"claims": []}, "AGENT_DRAFT_INVALID"),
])
def test_role_adapter_output_error_returns_controlled_no_result(monkeypatch, payload, failure):
    from types import SimpleNamespace
    from backend.graph.answer_flow import create_answer_flow

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "_invoke_structured",
                        lambda schema, **_: schema.model_validate(payload))
    flow = create_answer_flow(
        **{key: value for key, value in llm_adapters.create_workflow_adapters().items()
           if key in {"fix_plan_agent", "standard_mapping_agent", "recheck_agent", "verifier"}},
        approval_recorder=lambda *_: pytest.fail("승인 이력에 기록됨"),
    )
    # 실제 모드 작성기는 답변 요구사항을 필수로 받는다(f58c77d). 요구사항이 없으면
    # 출력 검사 전에 AGENT_DRAFT_INVALID로 끝나므로, 유효한 요구사항을 넣어 출력 오류 경로를 시험한다.
    requirements = [{
        "requirement_id": "R1", "requirement": "Fixture requirement", "conditions": [],
        "support": "supported", "evidence_chunk_ids": [CHUNK_ID], "reason": "Fixture reason",
    }]
    result = flow.nodes["fix_plan_agent"](
        {"task": "fix_plan", "question": "Fixture request", "retrieval_hits": _hits(),
         "answer_requirements": requirements},
        SimpleNamespace(context={}),
    )
    assert result == {"status": "no_result", "failure_reason": failure, "draft": {}, "citations": []}


def test_verifier_reason_limit_fails_closed_without_retry_or_raw_output(monkeypatch):
    invalid_reason = "x" * 1_201
    result, writer_calls, approval_calls = _invoke_graph(
        monkeypatch,
        [{"valid": False, "reason": invalid_reason}],
    )

    assert result["status"] == "no_result"
    assert result["failure_reason"] == "VERIFIER_OUTPUT_INVALID"
    assert result["verification_result"] == {
        "valid": False, "reason": "VERIFIER_OUTPUT_INVALID",
    }
    assert len(writer_calls) == 1
    assert result.get("__interrupt__") is None
    assert approval_calls == []
    assert invalid_reason not in repr(result)


def test_verifier_reason_length_boundary_is_explicit():
    schema = llm_adapters._VerificationDecision
    assert len(schema(valid=False, reason="x" * 1_200).reason) == 1_200
    with pytest.raises(ValidationError):
        schema(valid=False, reason="x" * 1_201)


@pytest.mark.parametrize(("valid", "reason"), [
    (True, "Evidence and task checks passed."),
    (False, "Claim 1: evidence support fails; the cited text does not support this assertion."),
    (False, "Task-level failure: evidence supports the claims, but the requested recheck is missing."),
])
def test_verifier_transmits_consistency_rules_and_preserves_decision(monkeypatch, valid, reason):
    import json
    from types import SimpleNamespace
    from backend.contracts import Claim, Draft
    from backend.services.llm import LLMRunUsage

    captured = {}

    class Model:
        model_name = "offline-verifier"

        def with_structured_output(self, schema, method):
            captured["schema"] = schema
            assert method == "function_calling"
            return self

        def invoke(self, messages, config):
            captured["messages"] = messages
            return {"valid": valid, "reason": reason}

    def create_model(**kwargs):
        captured["model_options"] = kwargs
        return Model()

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "create_chat_model", create_model)
    draft = Draft(draft_id="offline-draft", claims=[
        Claim(text="Use bound SQL parameters.", citation_ids=[CHUNK_ID]),
    ])
    question = "How should Java SQL input values be handled?"
    code = "String sql = query + input;"
    hits = _hits()
    verifier = llm_adapters.create_workflow_adapters()["verifier"]
    result = verifier(
        draft=draft, question=question, task="fix_plan", code_snippet=code,
        retrieval_hits=hits,
        runtime=SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=9)}),
    )
    system, human = captured["messages"]
    payload = json.loads(human.content)
    assert payload["question"] == question and payload["code_snippet"] == code
    assert payload["draft_claims"] == [claim.model_dump(mode="json") for claim in draft.claims]
    assert payload["candidate_chunks"][0]["text"] == hits[0]["chunk"]["text"]
    assert "directly supported by its cited candidate text" in system.content
    assert "Check separately" not in system.content
    assert "When code_snippet is null or blank" in system.content
    assert "at most 300 characters" in system.content
    assert captured["model_options"]["max_tokens"] == 500
    assert set(captured["schema"].model_fields) == {"valid", "reason", "issues"}
    assert "one-based claim_number" in system.content
    assert result == {"valid": valid, "reason": reason}


@pytest.mark.parametrize("reason_length", [848, 1_200])
def test_failed_verification_preserves_final_reason(monkeypatch, reason_length):
    reason = "r" * (reason_length - len(" final failure detail")) + " final failure detail"
    result, writer_calls, approval_calls = _invoke_graph(
        monkeypatch, [{"valid": False, "reason": reason}] * 2,
    )
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "verification_failed"
    assert result["verification_result"] == {"valid": False, "reason": reason}
    assert writer_calls[1] == {"valid": False, "reason": reason}
    assert len(writer_calls) == 2
    assert approval_calls == []
