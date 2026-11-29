"""G4 specialist composition contracts and failure boundaries."""
from __future__ import annotations

from hashlib import sha256

import pytest

from backend.graph.multi_agent_flow import create_multi_agent_subgraph
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash
from backend.services.langfuse_service import observe
from backend.services.llm import LLMCallBudgetExceeded, LLMRunUsage


def _hits():
    text = "Java SQL 쿼리에는 PreparedStatement 바인딩 변수를 사용한다."
    return normalize_hits([{
        "chunk_id": "synthetic-g4-c00001",
        "doc_id": "synthetic-g4",
        "source_sha256": "a" * 64,
        "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1,
        "score": 1.0,
        "retrieval_method": "synthetic",
    }])


def _standard_review(chunk_id="synthetic-g4-c00001"):
    return {
        "applicable_requirements": [{
            "statement": "Use bound parameters for SQL values.",
            "evidence_chunk_ids": [chunk_id],
        }],
        "unconfirmed": [],
    }


def _remediation_review(chunk_id="synthetic-g4-c00001"):
    return {
        "code_specific_analysis_available": True,
        "candidate_fixes": [{
            "recommendation": "Bind the input as a PreparedStatement parameter.",
            "evidence_chunk_ids": [chunk_id],
        }],
        "retest_items": [{
            "check": "Confirm the query uses a bound parameter for the input value.",
            "evidence_chunk_ids": [chunk_id],
        }],
        "unconfirmed": [],
    }


def _state(*, hits=None, task="fix_plan", evidence_sufficient=True, code="String id = input;"):
    candidates = hits if hits is not None else _hits()
    return {
        "task": task,
        "question": "How should Java SQL injection be prevented?",
        "code_snippet": code,
        "retrieval_hits": candidates,
        "retrieval_hash": retrieval_snapshot_hash(candidates),
        "evidence_sufficient": evidence_sufficient,
        "status": "running",
    }


def _graph(standard_agent, remediation_agent):
    return create_multi_agent_subgraph(
        standard_evidence_agent=standard_agent,
        remediation_recheck_agent=remediation_agent,
    )


@pytest.mark.parametrize("capture", ["0", "1"])
def test_specialist_results_are_linked_without_exporting_unapproved_content(
    monkeypatch, recorder, capture,
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", capture)
    standard = _standard_review()
    standard["unconfirmed"] = ["기준 판본의 적용 시점 미확인"]
    with observe("proj3.test.specialists"):
        result = _graph(
            lambda state, *, runtime: standard,
            lambda state, *, runtime, standard_evidence: _remediation_review(),
        ).invoke(_state(), context={"deep_agent_enabled": False})
    outputs = [value["output"] for name, value in recorder
               if name == "update" and isinstance(value.get("output"), dict)
               and "specialist_review_status" in value["output"]]
    assert [row["node_name"] for row in outputs] == [
        "g4_standard_evidence_agent", "g4_remediation_recheck_agent",
    ]
    assert result["multi_agent_status"] == "success"
    first, second = outputs
    assert first["applicable_requirements_count"] == 1
    assert first["unconfirmed_count"] == 1
    assert second["candidate_fixes_count"] == second["retest_items_count"] == 1
    assert second["code_specific_analysis_available"] is True
    for row in outputs:
        assert row["specialist_review_status"] == "validated"
        assert row["specialist_review_citation_refs"] == ["synthetic-g4-c00001"]
        assert row["specialist_review_citation_count"] == 1
        assert row["specialist_review_refs_truncated"] is False
        assert len(row["specialist_review_sha256"]) == 64
        assert ("specialist_review" in row) is (capture == "1")
    if capture == "1":
        assert first["specialist_review"] == standard
        assert second["specialist_review"] == _remediation_review()
    else:
        assert "기준 판본의 적용 시점 미확인" not in repr(recorder)
        assert standard["applicable_requirements"][0]["statement"] not in repr(recorder)
    starts = [value for name, value in recorder if name == "start"]
    assert starts[0]["trace_context"] is None
    assert all(value["trace_context"] == {
        "trace_id": "fixture-trace", "parent_span_id": "fixture-span",
    } for value in starts[1:])


def test_completed_first_review_remains_observable_when_second_agent_fails(
    monkeypatch, recorder,
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", "1")
    def fail(*args, **kwargs):
        raise RuntimeError("DO_NOT_EXPORT_PRIVATE_ERROR")
    result = _graph(lambda state, *, runtime: _standard_review(), fail).invoke(
        _state(), context={"deep_agent_enabled": False},
    )
    outputs = [value["output"] for name, value in recorder
               if name == "update" and isinstance(value.get("output"), dict)]
    completed = [row for row in outputs if "specialist_review" in row]
    assert len(completed) == 1
    assert completed[0]["specialist_review"] == _standard_review()
    assert any(row.get("failure_code") == "G4_SUBAGENT_INVOCATION_FAILED"
               and row.get("result_status") == "partial" for row in outputs)
    assert result["multi_agent_memo"] is None
    assert result["multi_agent_evidence_mapping"] is None
    assert "DO_NOT_EXPORT_PRIVATE_ERROR" not in repr(recorder)


def test_specialists_run_serially_with_least_privilege_inputs_and_shared_snapshot():
    calls = []
    initial = _state()
    expected_hash = initial["retrieval_hash"]

    def standard_agent(state, *, runtime):
        calls.append("standard")
        assert "code_snippet" not in state
        assert "analysis_memo" not in state
        assert state["retrieval_hash"] == expected_hash
        # An agent can mutate only its private snapshot copy.
        state["retrieval_hits"][0]["chunk"]["text"] = "mutated by specialist"
        return _standard_review()

    def remediation_agent(state, *, runtime, standard_evidence):
        calls.append("remediation")
        assert state["code_snippet"] == initial["code_snippet"]
        assert state["retrieval_hash"] == expected_hash
        assert state["retrieval_hits"][0]["chunk"]["text"] != "mutated by specialist"
        assert standard_evidence == _standard_review()
        return _remediation_review()

    result = _graph(standard_agent, remediation_agent).invoke(
        initial,
        context={
            "deep_agent_enabled": False,
            "workflow_run_usage": LLMRunUsage(max_attempts=9),
        },
    )

    assert calls == ["standard", "remediation"]
    assert result["multi_agent_status"] == "success"
    assert result["multi_agent_attempts"] == 2
    assert result["multi_agent_error_type"] is None
    assert result["multi_agent_memo"]["retrieval_hash"] == expected_hash
    assert result["multi_agent_evidence_mapping"] is None


@pytest.mark.parametrize(
    ("task", "evidence_sufficient"),
    [("map_standard", True), ("fix_plan", False)],
)
def test_noneligible_request_skips_specialists(task, evidence_sufficient):
    def unexpected(*_args, **_kwargs):
        pytest.fail("noneligible request invoked a specialist")

    result = _graph(unexpected, unexpected).invoke(
        _state(task=task, evidence_sufficient=evidence_sufficient),
        context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "skipped"
    assert result["multi_agent_attempts"] == 0
    assert result["multi_agent_memo"] is None


def test_deep_agent_conflict_fails_before_any_specialist_call():
    def unexpected(*_args, **_kwargs):
        pytest.fail("conflicting orchestration modes invoked a specialist")

    result = _graph(unexpected, unexpected).invoke(
        _state(), context={"deep_agent_enabled": True},
    )

    assert result["multi_agent_status"] == "failed"
    assert result["multi_agent_error_type"] == "G4_ORCHESTRATION_MODE_CONFLICT"
    assert result["multi_agent_attempts"] == 0


def test_unknown_candidate_citation_discards_first_result_and_stops():
    calls = []

    def standard_agent(_state, *, runtime):
        calls.append("standard")
        return _standard_review("not-a-candidate")

    def remediation_agent(*_args, **_kwargs):
        calls.append("remediation")
        return _remediation_review()

    result = _graph(standard_agent, remediation_agent).invoke(
        _state(), context={"deep_agent_enabled": False},
    )

    assert calls == ["standard"]
    assert result["multi_agent_status"] == "invalid_output"
    assert result["multi_agent_error_type"] == "G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES"
    assert result["multi_agent_evidence_mapping"] is None
    assert result["multi_agent_memo"] is None


def test_second_agent_failure_discards_partial_mapping_and_sanitizes_error():
    def standard_agent(_state, *, runtime):
        return _standard_review()

    def remediation_agent(*_args, **_kwargs):
        raise RuntimeError("private prompt contents")

    result = _graph(standard_agent, remediation_agent).invoke(
        _state(), context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "failed"
    assert result["multi_agent_attempts"] == 2
    assert result["multi_agent_error_type"] == "G4_SUBAGENT_INVOCATION_FAILED"
    assert result["multi_agent_evidence_mapping"] is None
    assert result["multi_agent_memo"] is None
    assert "private prompt contents" not in str(result)


def test_budget_exhaustion_is_explicit_and_fails_closed():
    def standard_agent(_state, *, runtime):
        raise LLMCallBudgetExceeded(max_attempts=9)

    def unexpected(*_args, **_kwargs):
        pytest.fail("budget exhaustion must stop the sequence")

    result = _graph(standard_agent, unexpected).invoke(
        _state(), context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "budget_exceeded"
    assert result["multi_agent_error_type"] == "G4_SUBAGENT_BUDGET_EXCEEDED"
    assert result["multi_agent_attempts"] == 1
    assert result["multi_agent_memo"] is None


def test_code_free_remediation_cannot_claim_code_specific_analysis():
    def standard_agent(_state, *, runtime):
        return _standard_review()

    def remediation_agent(_state, *, runtime, standard_evidence):
        return _remediation_review()

    result = _graph(standard_agent, remediation_agent).invoke(
        _state(code=" \n\t "), context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "invalid_output"
    assert result["multi_agent_error_type"] == "G4_SUBAGENT_OUTPUT_INVALID"
    assert result["multi_agent_memo"] is None


def test_retrieval_hash_mismatch_skips_agents():
    def unexpected(*_args, **_kwargs):
        pytest.fail("invalid retrieval snapshot invoked a specialist")

    state = _state()
    state["retrieval_hash"] = "0" * 64
    result = _graph(unexpected, unexpected).invoke(
        state, context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "invalid_output"
    assert result["multi_agent_error_type"] == "G4_RETRIEVAL_HASH_MISMATCH"
    assert result["multi_agent_attempts"] == 0




def test_no_applicable_requirement_routes_to_evidence_only_memo():
    def standard_agent(_state, *, runtime):
        return {"applicable_requirements": [], "unconfirmed": ["해당 판본의 항목을 후보에서 확인하지 못했다."]}

    def remediation_agent(*_args, **_kwargs):
        pytest.fail("remediation must not run without an applicable requirement")

    result = _graph(standard_agent, remediation_agent).invoke(
        _state(), context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "success"
    assert result["multi_agent_attempts"] == 1
    memo = result["multi_agent_memo"]
    assert memo["route"] == {
        "subagents": ["standard_evidence"],
        "reason": "NO_APPLICABLE_REQUIREMENT",
        "remediation_mode": None,
    }
    assert memo["remediation_recheck"] is None


@pytest.mark.parametrize(("code", "mode"), [("String id = input;", "code_specific"), (None, "general")])
def test_route_records_remediation_mode_from_code_presence(code, mode):
    def standard_agent(_state, *, runtime):
        return _standard_review()

    def remediation_agent(state, *, runtime, standard_evidence):
        review = _remediation_review()
        review["code_specific_analysis_available"] = mode == "code_specific"
        return review

    state = _state(code=code)
    if code is None:
        del state["code_snippet"]
    result = _graph(standard_agent, remediation_agent).invoke(
        state, context={"deep_agent_enabled": False},
    )

    assert result["multi_agent_status"] == "success"
    assert result["multi_agent_memo"]["route"] == {
        "subagents": ["standard_evidence", "remediation_recheck"],
        "reason": "APPLICABLE_REQUIREMENTS_FOUND",
        "remediation_mode": mode,
    }


def test_subgraph_returns_only_its_output_keys():
    result = _graph(
        lambda _state, *, runtime: _standard_review(),
        lambda _state, *, runtime, standard_evidence: _remediation_review(),
    ).invoke(_state(), context={"deep_agent_enabled": False})

    assert set(result) <= {
        "failure_reason", "multi_agent_status", "multi_agent_attempts",
        "multi_agent_error_type", "multi_agent_retrieval_hash",
        "multi_agent_evidence_mapping", "multi_agent_memo",
    }
    assert "g4_remediation_mode" not in result
    assert "code_snippet" not in result


def test_route_contract_rejects_inconsistent_memo():
    from pydantic import ValidationError

    from backend.graph.multi_agent_contracts import G4_SUBAGENT_TOOLS, MultiAgentMemo

    with pytest.raises(ValidationError):
        MultiAgentMemo.model_validate({
            "retrieval_hash": "a" * 64,
            "route": {
                "subagents": ["standard_evidence"],
                "reason": "NO_APPLICABLE_REQUIREMENT",
                "remediation_mode": None,
            },
            "standard_evidence": _standard_review(),
            "remediation_recheck": _remediation_review(),
        })
    assert G4_SUBAGENT_TOOLS == {
        "standard_evidence": (),
        "remediation_recheck": ("read_candidate_chunk",),
    }
