from hashlib import sha256

from backend.contracts import Chunk, RetrievalHit
from backend.graph.deep_agent_eval import build_deep_agent_eval_graph, retrieval_hash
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
    }
    case.update(overrides)
    return case


def _context(enabled):
    return {
        "deep_agent_enabled": enabled,
        "deep_agent_run_usage": LLMRunUsage(max_attempts=3),
    }


def test_graph_routes_both_arms_through_same_writer_and_verifier():
    deep_calls, writer_calls, verifier_calls = [], [], []

    def deep_agent(state, runtime):
        deep_calls.append(runtime.context["deep_agent_enabled"])
        return {"analysis_memo": {"issue_summary": "fresh"}, "deep_agent_status": "success"}

    def writer(state, runtime):
        writer_calls.append(state.get("analysis_memo"))
        return {
            "draft": {
                "draft_id": "draft-1",
                "claims": [{"text": "fix", "citation_ids": ["doc-1-c00001"]}],
                "retest_status": "NOT_PERFORMED",
            },
            "draft_status": "success",
        }

    def verifier(state, runtime):
        verifier_calls.append(state.get("analysis_memo"))
        return {"verification_result": {"passed": True, "status": "passed"}}

    graph = build_deep_agent_eval_graph(
        deep_agent_node=deep_agent,
        answer_writer=writer,
        answer_verifier=verifier,
    )
    off = graph.invoke(_case(deep_agent_enabled=True), context=_context(False))
    on = graph.invoke(_case(), context=_context(True))

    assert off["comparison_status"] == on["comparison_status"] == "answered"
    assert off["deep_agent_status"] == "skipped"
    assert off["analysis_memo"] is None
    assert on["analysis_memo"] == {"issue_summary": "fresh"}
    assert deep_calls == [True]
    assert writer_calls == verifier_calls == [None, {"issue_summary": "fresh"}]


def test_verification_rejection_allows_one_revision_on_same_state():
    writer_calls = []
    verifier_calls = 0

    def writer(state, runtime):
        writer_calls.append((state["retrieval_hits"], state["verification_retry_count"]))
        return {
            "draft": {
                "draft_id": f"draft-{len(writer_calls)}",
                "claims": [{"text": "fix", "citation_ids": ["doc-1-c00001"]}],
                "retest_status": "NOT_PERFORMED",
            },
            "draft_status": "success",
        }

    def verifier(state, runtime):
        nonlocal verifier_calls
        verifier_calls += 1
        if verifier_calls == 1:
            return {"verification_result": {"passed": False, "status": "rejected"}}
        return {"verification_result": {"passed": True, "status": "passed"}}

    result = build_deep_agent_eval_graph(
        answer_writer=writer,
        answer_verifier=verifier,
    ).invoke(_case(), context=_context(False))

    assert result["comparison_status"] == "answered"
    assert result["verification_retry_count"] == 1
    assert [retry for _, retry in writer_calls] == [0, 1]
    assert writer_calls[0][0] == writer_calls[1][0]
    assert verifier_calls == 2


def test_revision_schema_failure_is_not_reported_as_verification_failure():
    writer_calls = 0

    def writer(state, runtime):
        nonlocal writer_calls
        writer_calls += 1
        if writer_calls == 1:
            return {
                "draft": {
                    "draft_id": "draft-valid",
                    "claims": [{"text": "fix", "citation_ids": ["doc-1-c00001"]}],
                    "retest_status": "NOT_PERFORMED",
                },
                "draft_status": "success",
            }
        return {
            "draft": None,
            "draft_status": "schema_invalid",
            "draft_error_type": "ValidationError",
            "draft_diagnostics": {
                "schema_repairs": [{"code": "OUTPUT_SCHEMA_INVALID", "fields": []}],
                "final_error": {"code": "OUTPUT_SCHEMA_INVALID", "type": "ValidationError", "fields": []},
            },
            "draft_schema_repair_attempts": 1,
        }

    def verifier(state, runtime):
        return {"verification_result": {
            "passed": False,
            "status": "rejected",
            "unsupported_claim_indexes": [0],
        }}

    result = build_deep_agent_eval_graph(
        answer_writer=writer,
        answer_verifier=verifier,
    ).invoke(_case(), context=_context(False))

    assert result["draft_status"] == "schema_invalid"
    assert result["verification_result"]["status"] == "rejected"
    assert result["comparison_status"] == "draft_failed"
    assert writer_calls == 2


def test_ineligible_task_skips_all_generation_nodes():
    def forbidden_node(state, runtime):
        raise AssertionError("ineligible task must not reach generation")

    result = build_deep_agent_eval_graph(
        deep_agent_node=forbidden_node,
        answer_writer=forbidden_node,
        answer_verifier=forbidden_node,
    ).invoke(_case(task="recheck_items"), context=_context(True))

    assert result["deep_agent_status"] == "skipped"
    assert result["comparison_status"] == "no_result"


def test_retrieval_hash_tracks_snapshot_and_config():
    case = _case()
    assert retrieval_hash(case) == retrieval_hash(case)
    assert retrieval_hash(case) != retrieval_hash(_case(retrieval_hits=[_hit("다른 근거")]))
    assert retrieval_hash(case) != retrieval_hash(_case(corpus_version="corpus-v2"))
    assert retrieval_hash(case) != retrieval_hash(_case(retrieval_config={"rrf_k": 60}))
