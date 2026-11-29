from hashlib import sha256

from backend.contracts import Chunk, RetrievalHit
from backend.graph.deep_agent_eval import (
    build_deep_agent_eval_graph,
    retrieval_hash,
    run_paired_case,
    run_paired_cases,
)
from backend.services.llm import LLMRunUsage


def _hit(text="PreparedStatement에 바인딩 변수를 사용한다."):
    return RetrievalHit(
        chunk=Chunk(
            chunk_id="doc-1-c00001",
            doc_id="doc-1",
            source_sha256="a" * 64,
            text=text,
            start=0,
            end=len(text),
            text_sha256=sha256(text.encode()).hexdigest(),
            page_index=1,
            document_version="v1",
        ),
        rank=1,
        score=0.9,
        retrieval_method="rrf",
    )


def _case(**overrides):
    case = {
        "case_id": "case-1",
        "task": "fix_plan",
        "question": "SQL 삽입 문제를 어떻게 수정해야 하나요?",
        "code_snippet": "query = \"SELECT * FROM users WHERE id='\" + id;",
        "retrieval_hits": [_hit()],
        "evidence_sufficient": True,
        "corpus_version": "corpus-v1",
        # A reused input must not leak a previous arm's state.
        "analysis_memo": {"issue_summary": "stale"},
        "deep_agent_status": "success",
    }
    case.update(overrides)
    return case


def _draft(draft_id="draft-1"):
    return {
        "draft_id": draft_id,
        "claims": [{"text": "PreparedStatement에 바인딩 변수를 사용합니다.", "citation_ids": ["doc-1-c00001"]}],
        "retest_status": "NOT_PERFORMED",
    }


def test_paired_case_uses_server_context_and_resets_each_arm(monkeypatch):
    from backend.graph import deep_agent_eval_nodes

    monkeypatch.setattr(deep_agent_eval_nodes, "DEMO_MODE", True)
    calls = []

    def fake_deep_agent(state, runtime):
        calls.append((runtime.context["deep_agent_enabled"], state.get("analysis_memo")))
        return {
            "analysis_memo": {"issue_summary": "fresh memo"},
            "deep_agent_status": "success",
            "deep_agent_attempts": 1,
            "deep_agent_error_type": None,
            "deep_agent_prompt_version": "fixture-v1",
        }

    result = run_paired_case(
        build_deep_agent_eval_graph(deep_agent_node=fake_deep_agent),
        _case(),
        run_id="run-a",
    )

    assert result["mode"] == "paired_fix_plan"
    assert result["arms"]["off"]["deep_agent_status"] == "skipped"
    assert result["arms"]["off"]["analysis_memo"] is None
    assert result["arms"]["off"]["deep_agent_attempts"] == 0
    assert result["arms"]["on"]["analysis_memo"] == {"issue_summary": "fresh memo"}
    assert result["arms"]["off"]["comparison_status"] == "demo"
    assert result["arms"]["on"]["comparison_status"] == "demo"
    assert calls == [(True, None)]
    assert result["arms"]["off"]["thread_id"] != result["arms"]["on"]["thread_id"]
    assert len(result["retrieval_hash"]) == 64


def test_batch_rejects_duplicate_case_ids():
    graph = build_deep_agent_eval_graph()
    try:
        list(run_paired_cases(graph, [_case(), _case()]))
    except ValueError as exc:
        assert str(exc) == "DUPLICATE_EVAL_CASE_ID"
    else:
        raise AssertionError("duplicate case ids must be rejected")


def test_verifier_rejection_revises_once_with_same_evidence():
    deep_calls = []
    writer_calls = []
    verify_counts = {"off": 0, "on": 0}

    def fake_deep_agent(state, runtime):
        deep_calls.append(True)
        return {"analysis_memo": {"issue_summary": "fresh memo"}, "deep_agent_status": "success"}

    def arm(state):
        return "on" if state.get("analysis_memo") else "off"

    def fake_writer(state, runtime):
        writer_calls.append({
            "arm": arm(state),
            "retry": state.get("verification_retry_count"),
            "hash": state["retrieval_hash"],
            "previous_verification": state.get("verification_result"),
        })
        return {"draft": _draft(f"draft-{len(writer_calls)}"), "draft_status": "success"}

    def fake_verifier(state, runtime):
        which = arm(state)
        verify_counts[which] += 1
        if verify_counts[which] == 1:
            return {"verification_result": {
                "passed": False,
                "status": "rejected",
                "unsupported_claim_indexes": [0],
            }}
        return {"verification_result": {"passed": True, "status": "passed", "unsupported_claim_indexes": []}}

    result = run_paired_case(
        build_deep_agent_eval_graph(
            deep_agent_node=fake_deep_agent,
            answer_writer=fake_writer,
            answer_verifier=fake_verifier,
        ),
        _case(),
        run_id="single-revision",
    )

    assert all(arm["verification_retry_count"] == 1 for arm in result["arms"].values())
    assert all(arm["comparison_status"] == "answered" for arm in result["arms"].values())
    assert [row["retry"] for row in writer_calls] == [0, 1, 0, 1]
    assert all(row["hash"] == result["retrieval_hash"] for row in writer_calls)
    assert writer_calls[1]["previous_verification"]["status"] == "rejected"
    assert writer_calls[3]["previous_verification"]["status"] == "rejected"
    assert len(deep_calls) == 1


def test_deep_agent_failure_falls_back_to_common_writer():
    def fake_deep_agent(state, runtime):
        return {"deep_agent_status": "failed", "deep_agent_error_type": "RuntimeError"}

    def fake_writer(state, runtime):
        assert state.get("analysis_memo") is None
        return {"draft": _draft(), "draft_status": "success"}

    def fake_verifier(state, runtime):
        return {"verification_result": {"passed": True, "status": "passed", "unsupported_claim_indexes": []}}

    result = run_paired_case(
        build_deep_agent_eval_graph(
            deep_agent_node=fake_deep_agent,
            answer_writer=fake_writer,
            answer_verifier=fake_verifier,
        ),
        _case(),
        run_id="fallback",
    )

    assert result["arms"]["on"]["fallback"] is True
    assert result["arms"]["on"]["fallback_reason"] == "RuntimeError"
    assert result["arms"]["on"]["comparison_status"] == "answered"
