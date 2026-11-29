from hashlib import sha256

import pytest
from langgraph.checkpoint.memory import MemorySaver

from backend.contracts import Scope
from backend.graph.build import build_graph
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash


CHUNK_ID = "synthetic-g4-c00001"


def _hits():
    text = "Java SQL 쿼리에는 PreparedStatement 바인딩 변수를 사용한다."
    return normalize_hits([{
        "chunk_id": CHUNK_ID,
        "doc_id": "synthetic-g4",
        "source_sha256": "a" * 64,
        "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1,
        "score": 1.0,
        "retrieval_method": "synthetic",
    }])


def _standard_review(chunk_id=CHUNK_ID):
    return {
        "applicable_requirements": [{
            "statement": "Use bound parameters for SQL values.",
            "evidence_chunk_ids": [chunk_id],
        }],
        "unconfirmed": [],
    }


def _remediation_review():
    return {
        "code_specific_analysis_available": True,
        "candidate_fixes": [{
            "recommendation": "Bind the input as a PreparedStatement parameter.",
            "evidence_chunk_ids": [CHUNK_ID],
        }],
        "retest_items": [{
            "check": "Confirm the query uses a bound parameter for the input value.",
            "evidence_chunk_ids": [CHUNK_ID],
        }],
        "unconfirmed": [],
    }


def _pipeline(*, standard_agent, remediation_agent, writer, verifier=None, grader=None):
    hits = _hits()
    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=lambda _question, *, k: hits[:k],
        checkpointer=MemorySaver(),
        evidence_grader=grader or (lambda **_kwargs: {"sufficient": True}),
        query_rewriter=lambda **_kwargs: pytest.fail("sufficient evidence must not rewrite"),
        standard_mapping_agent=lambda **_kwargs: pytest.fail("wrong task route"),
        fix_plan_agent=writer,
        recheck_agent=lambda **_kwargs: pytest.fail("wrong task route"),
        verifier=verifier or (lambda **_kwargs: True),
        approval_recorder=lambda *_args: None,
        standard_evidence_agent=standard_agent,
        remediation_recheck_agent=remediation_agent,
    )
    scope = Scope(user_id="synthetic-user", project_id="synthetic-project")
    state = {
        "task": "fix_plan",
        "question": "How should Java SQL injection be prevented?",
        "code_snippet": "String id = input;",
        "scope": scope.model_dump(),
    }
    return graph, state, hits


def test_multi_agent_route_synthesizes_memo_before_writer_and_verification_retry():
    events = []
    writer_memos = []
    verifier_results = iter([False, True])
    expected_hash = retrieval_snapshot_hash(_hits())

    def standard_agent(state, *, runtime):
        events.append("standard_evidence")
        assert state["retrieval_hash"] == expected_hash
        return _standard_review()

    def remediation_agent(state, *, runtime, standard_evidence):
        events.append("remediation_recheck")
        assert state["retrieval_hash"] == expected_hash
        assert standard_evidence == _standard_review()
        return _remediation_review()

    def writer(state, *, runtime, analysis_memo=None, verification_feedback=None):
        events.append("writer")
        writer_memos.append(analysis_memo)
        text = "Use a bound parameter." if len(writer_memos) == 1 else "Use PreparedStatement parameters."
        return {
            "draft_id": "synthetic-draft",
            "claims": [{"text": text, "citation_ids": [CHUNK_ID]}],
        }

    def verifier(**_kwargs):
        events.append("verifier")
        return {"valid": next(verifier_results), "reason": "synthetic review"}

    graph, state, _ = _pipeline(
        standard_agent=standard_agent,
        remediation_agent=remediation_agent,
        writer=writer,
        verifier=verifier,
    )
    result = graph.invoke(
        state,
        config={"configurable": {"thread_id": "g4-multi-success"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": True},
    )

    assert events == [
        "standard_evidence", "remediation_recheck", "writer", "verifier",
        "writer", "verifier",
    ]
    assert result["orchestration_mode"] == "g4_multi_agent"
    assert result["multi_agent_status"] == "success"
    assert result["multi_agent_memo"]["retrieval_hash"] == expected_hash
    # 조치 계획 작성에는 재검사 제안을 빼고 넘기며, 상태의 메모 원본은 그대로 둔다.
    assert result["multi_agent_memo"]["remediation_recheck"]["retest_items"]
    expected_writer_memo = {
        **result["multi_agent_memo"],
        "remediation_recheck": {
            key: value
            for key, value in result["multi_agent_memo"]["remediation_recheck"].items()
            if key != "retest_items"
        },
    }
    assert writer_memos[0] == writer_memos[1] == expected_writer_memo
    assert result.get("__interrupt__")


def test_single_agent_route_never_calls_specialists_and_keeps_writer_memo_empty():
    writer_memos = []

    def unexpected(*_args, **_kwargs):
        pytest.fail("single-agent route called a G4 specialist")

    def writer(_state, *, runtime, analysis_memo=None, verification_feedback=None):
        writer_memos.append(analysis_memo)
        return {
            "draft_id": "synthetic-draft",
            "claims": [{"text": "Use a bound parameter.", "citation_ids": [CHUNK_ID]}],
        }

    graph, state, _ = _pipeline(
        standard_agent=unexpected,
        remediation_agent=unexpected,
        writer=writer,
    )
    result = graph.invoke(
        state,
        config={"configurable": {"thread_id": "g4-single"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": False},
    )

    assert result["orchestration_mode"] == "single_agent"
    assert result["multi_agent_status"] == "skipped"
    assert result["multi_agent_attempts"] == 0
    assert writer_memos == [None]
    assert result.get("__interrupt__")


def test_multi_agent_failure_ends_without_single_writer_fallback_or_approval():
    calls = []

    def standard_agent(_state, *, runtime):
        calls.append("standard_evidence")
        return _standard_review("not-a-candidate")

    def remediation_agent(*_args, **_kwargs):
        calls.append("remediation_recheck")
        return _remediation_review()

    def writer(*_args, **_kwargs):
        calls.append("writer")
        pytest.fail("failed G4 route must not fall back to the single writer")

    graph, state, _ = _pipeline(
        standard_agent=standard_agent,
        remediation_agent=remediation_agent,
        writer=writer,
    )
    result = graph.invoke(
        state,
        config={"configurable": {"thread_id": "g4-failure"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": True},
    )

    assert calls == ["standard_evidence"]
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES"
    assert result["multi_agent_status"] == "invalid_output"
    assert result["multi_agent_memo"] is None
    assert not result.get("__interrupt__")


def test_shared_workflow_budget_stops_g4_before_provider_creation(monkeypatch):
    from backend.graph import llm_adapters
    from backend.services.llm import LLMRunUsage

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    provider_creations = []

    def unexpected_provider(**_kwargs):
        provider_creations.append(True)
        pytest.fail("an exhausted workflow budget must stop before provider setup")

    monkeypatch.setattr(llm_adapters, "create_chat_model", unexpected_provider)

    def unexpected_writer(*_args, **_kwargs):
        pytest.fail("budget exhaustion must not fall back to the single writer")

    graph, state, _ = _pipeline(
        standard_agent=None,
        remediation_agent=None,
        writer=unexpected_writer,
    )
    usage = LLMRunUsage(max_attempts=1)
    prior_request = usage.begin(model="fixture/model")
    usage.finish(prior_request, success=True)

    result = graph.invoke(
        state,
        config={"configurable": {"thread_id": "g4-budget-exhausted"}},
        context={
            "deep_agent_enabled": False,
            "multi_agent_enabled": True,
            "workflow_run_usage": usage,
        },
    )

    assert provider_creations == []
    assert usage.snapshot()["attempts"] == 1
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "G4_SUBAGENT_BUDGET_EXCEEDED"
    assert result["multi_agent_status"] == "budget_exceeded"
    assert result["multi_agent_attempts"] == 1
    assert result["multi_agent_memo"] is None
    assert not result.get("__interrupt__")


def test_conflicting_runtime_modes_fail_closed_without_calling_specialists():
    def unexpected(*_args, **_kwargs):
        pytest.fail("conflicting modes must fail before specialist invocation")

    graph, state, _ = _pipeline(
        standard_agent=unexpected,
        remediation_agent=unexpected,
        writer=unexpected,
    )
    result = graph.invoke(
        state,
        config={"configurable": {"thread_id": "g4-mode-conflict"}},
        context={"deep_agent_enabled": True, "multi_agent_enabled": True},
    )

    assert result["status"] == "no_result"
    assert result["failure_reason"] == "G4_ORCHESTRATION_MODE_CONFLICT"
    assert result["multi_agent_status"] == "failed"
    assert result["multi_agent_error_type"] == "G4_ORCHESTRATION_MODE_CONFLICT"


def test_insufficient_evidence_never_enters_multi_agent_route():
    specialist_calls = []
    rewrite_calls = []
    hits = _hits()

    def specialist(*_args, **_kwargs):
        specialist_calls.append(True)
        pytest.fail("insufficient evidence must bypass both specialists")

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=lambda _question, *, k: hits[:k],
        checkpointer=MemorySaver(),
        evidence_grader=lambda **_kwargs: {"sufficient": False, "reason": "not enough"},
        query_rewriter=lambda **_kwargs: rewrite_calls.append(True) or f"rewritten query {len(rewrite_calls)}",
        fix_plan_agent=lambda **_kwargs: pytest.fail("insufficient evidence cannot draft"),
        verifier=lambda **_kwargs: pytest.fail("no draft to verify"),
        approval_recorder=lambda *_args: None,
        standard_evidence_agent=specialist,
        remediation_recheck_agent=specialist,
    )
    scope = Scope(user_id="synthetic-user", project_id="synthetic-project")
    result = graph.invoke(
        {
            "task": "fix_plan",
            "question": "How should Java SQL injection be prevented?",
            "scope": scope.model_dump(),
        },
        config={"configurable": {"thread_id": "g4-insufficient-evidence"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": True},
    )

    assert rewrite_calls == [True, True]
    assert specialist_calls == []
    assert result["status"] == "no_result"
    assert result["multi_agent_status"] == "skipped"
