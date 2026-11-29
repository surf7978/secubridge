"""실제 그래프에서 분기·채택 근거·재개를 검사한다. 공급자 응답만 모의한다."""
import json
from copy import deepcopy
from hashlib import sha256
from threading import RLock
from types import SimpleNamespace

import pytest
from langgraph.types import Command

from backend.graph.build import build_graph
from backend.graph import llm_adapters
from backend.graph.deep_agent_contracts import build_reader_tool, candidate_catalog, normalize_candidates
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash
from backend.services import langfuse_service as tracing
from backend.services.llm import LLMRunUsage, LLMCallBudgetExceeded


def hits():
    return normalize_hits([{
        "chunk_id": f"sample-{i}", "doc_id": "sample-doc", "source_sha256": "a" * 64,
        "text": text, "text_sha256": sha256(text.encode()).hexdigest(), "rank": i + 1,
        "document_title": "합성 Java 보안 예시", "source_url": "https://example.org/guide",
        "document_version": "시험판", "page_start": 4, "page_end": 5,
    } for i, text in enumerate(["바인딩을 사용한다.", "값을 쿼리와 분리한다.", "무관한 내용"])])


def review(sufficient=True):
    return {"sufficient": sufficient, "reason": "두 청크가 함께 질문을 지원한다.",
            "chunk_reviews": [{"chunk_id": f"sample-{i}", "support": support,
                               "reason": "합성 판정"}
                              for i, support in enumerate(["direct", "partial", "none"])],
            "requirements": [{
                "requirement_id": "R1", "requirement": "질문에 답하는 필수 요구사항",
                "conditions": [], "support": "supported" if sufficient else "unsupported",
                "evidence_chunk_ids": ["sample-0"] if sufficient else [],
                "reason": "요구사항 전체를 직접 뒷받침한다." if sufficient else "조건에 맞는 근거 없음.",
            }, {
                "requirement_id": "R2", "requirement": "함께 필요한 부분 요구사항",
                "conditions": [], "support": "partial" if sufficient else "unsupported",
                "evidence_chunk_ids": ["sample-1"] if sufficient else [],
                "reason": "일부 조건만 뒷받침한다." if sufficient else "조건에 맞는 근거 없음.",
            }]}


def invoke(*, decision=None, grade=None, router=None, resume=False, multi=False,
           question="자바 쿼리는 어떻게 고쳐?", locked=False):
    seen = []
    def record_writer(state, *, runtime, **kwargs):
        seen.append(("writer", deepcopy(state)))
        return {"draft_id": "sample-draft", "claims": [
            {"text": "입력값을 바인딩한다.", "citation_ids": ["sample-0"]}]}
    def standard(state, *, runtime):
        seen.append(("standard", deepcopy(state)))
        return {"applicable_requirements": [{"statement": "바인딩한다.",
                "evidence_chunk_ids": ["sample-0"]}], "unconfirmed": []}
    def remediation(state, *, runtime, standard_evidence):
        seen.append(("remediation", deepcopy(state)))
        return {"code_specific_analysis_available": False,
                "candidate_fixes": [{"recommendation": "바인딩한다.",
                                     "evidence_chunk_ids": ["sample-0"]}],
                "retest_items": [{"check": "입력값 분리 여부 확인",
                                  "evidence_chunk_ids": ["sample-1"]}], "unconfirmed": []}
    def retrieve(query, *, k):
        seen.append(("retrieve", query))
        return hits()
    def route(**kw):
        seen.append(("route", kw["question"]))
        return decision or {"task": "fix_plan", "reason": "수정 방법을 묻는다."}
    graph = build_graph(task_router=router or route, retriever=retrieve,
        evidence_grader=grade or (lambda **kw: review()),
        query_rewriter=lambda **kw: "다시 쓴 질의",
        standard_mapping_agent=record_writer, fix_plan_agent=record_writer,
        recheck_agent=record_writer, verifier=lambda **kw: seen.append(("verify", kw)) or True,
        approval_recorder=lambda *a: seen.append(("approval", a)),
        standard_evidence_agent=standard, remediation_recheck_agent=remediation)
    config = {"configurable": {"thread_id": "feedback-sample"}}
    context = {"multi_agent_enabled": multi, "deep_agent_enabled": False}
    if locked:
        context["task_locked"] = True
    result = graph.invoke({"question": question, "task": "map_standard",
                          "scope": {"user_id": "sample-user", "project_id": "sample-project"}},
                         config=config, context=context)
    if resume:
        result = graph.invoke(Command(resume={"approved": True, "draft_id": "sample-draft"}), config=config, context=context)
    return result, seen


@pytest.mark.parametrize("multi", [False, True])
def test_llm_selected_route_and_only_accepted_evidence_reach_consumers(multi):
    result, seen = invoke(multi=multi)
    assert result["task"] == "fix_plan" and result["requested_task"] == "map_standard"
    expected = hits()[:2]
    stages = {name: state for name, state in seen if name in {"standard", "remediation", "writer"}}
    assert set(stages) == ({"standard", "remediation", "writer"} if multi else {"writer"})
    for state in stages.values():
        assert state["retrieval_hits"] == expected
        assert state["retrieval_hash"] == retrieval_snapshot_hash(expected)
    verifier = next(value for name, value in seen if name == "verify")
    assert verifier["retrieval_hits"] == expected
    assert result["pregrade_retrieval_hash"] == retrieval_snapshot_hash(hits())
    assert result.get("__interrupt__")


@pytest.mark.parametrize("decision,code", [
    ({"task": None, "reason": "업무를 구분할 맥락이 부족하다."}, "SUPERVISOR_NO_ROUTE"),
    ({"task": "delete_database", "reason": "허용되지 않는 업무"}, "SUPERVISOR_OUTPUT_INVALID"),
    ({"task": "fix_plan"}, "SUPERVISOR_OUTPUT_INVALID"),
])
def test_no_route_and_invalid_route_never_search_or_fall_back(decision, code):
    result, seen = invoke(decision=decision)
    assert result["failure_reason"] == code
    assert [name for name, _ in seen] == ["route"]


@pytest.mark.parametrize("kind", ["missing", "duplicate", "foreign", "empty_support"])
def test_malformed_chunk_decisions_are_not_treated_as_evidence_absence(kind):
    value = review()
    rows = value["chunk_reviews"]
    if kind == "missing": rows.pop()
    if kind == "duplicate": rows[1]["chunk_id"] = "sample-0"
    if kind == "foreign": rows[1]["chunk_id"] = "unknown"
    if kind == "empty_support":
        for row in rows: row["support"] = "none"
    result, seen = invoke(grade=lambda **kw: value)
    assert result["failure_reason"] == "EVIDENCE_REVIEW_INVALID"
    assert [name for name, _ in seen] == ["route", "retrieve"]


def test_research_reuses_original_question_and_approval_resume_does_not_repeat_llm():
    questions = []
    def grade(**kw):
        questions.append(kw["question"])
        return review(sufficient=len(questions) > 1)
    result, seen = invoke(grade=grade, resume=True)
    assert questions == ["자바 쿼리는 어떻게 고쳐?"] * 2
    assert result["approved"] is True
    assert [name for name, _ in seen].count("route") == 1
    assert [name for name, _ in seen].count("writer") == 1
    assert [name for name, _ in seen].count("verify") == 1


def test_live_router_invokes_shared_model_boundary_with_supplied_schema(monkeypatch):
    captured = {}
    class Model:
        model_name = "fixture/model"
        def with_structured_output(self, schema, method):
            captured["schema"] = schema
            return self
        def invoke(self, messages, config):
            captured["payload"] = json.loads(messages[-1].content)
            return {"task": "recheck_items", "reason": "재검사를 요청한다."}
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "create_chat_model", lambda **kw: Model())
    router = llm_adapters.create_workflow_adapters()["task_router"]
    result = router(question="다 고쳤는데 뭘 확인해?", requested_task="fix_plan",
                    runtime=SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=10)}))
    assert result["task"] == "recheck_items"
    assert captured["payload"]["requested_task"] == "fix_plan"
    assert set(captured["schema"].model_fields) == {"task", "reason"}
    assert "gold_chunks" not in captured["payload"]
    runtime = SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=10)})
    result, seen = invoke(router=lambda **kw: router(**{**kw, "runtime": runtime}))
    assert result["task"] == "recheck_items"
    assert next(value for name, value in seen if name == "writer")["task"] == "recheck_items"


def test_budget_includes_tool_analysis_and_allowed_answer_revision():
    stages = [1, 3, 2, 1, 3, 1, 1, 1, 1, 1]  # 마지막 1: 후보 밖 인용만 남은 초안의 작성기 재호출
    assert llm_adapters.MAX_WORKFLOW_LLM_ATTEMPTS == sum(stages) == 15
    usage = LLMRunUsage(max_attempts=llm_adapters.MAX_WORKFLOW_LLM_ATTEMPTS)
    for _ in range(sum(stages)):
        attempt = usage.begin(model="fixture/model")
        usage.finish(attempt, success=True)
    assert usage.snapshot()["attempts"] == 15
    with pytest.raises(LLMCallBudgetExceeded, match="BUDGET"):
        usage.begin(model="fixture/model")


def test_source_metadata_is_identical_in_writer_catalog_and_reader(monkeypatch):
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    candidates = normalize_candidates(hits())
    writer, _ = llm_adapters._evidence({"retrieval_hits": hits()})
    catalog = candidate_catalog(candidates)
    reader = build_reader_tool(candidates, set(), RLock())
    read = json.loads(reader.invoke({"chunk_id": "sample-0"}))
    for key in ("document_title", "document_version", "source_url", "page_start", "page_end"):
        assert writer[0][key] == catalog[0][key] == read[key]


def test_rewrite_adapter_preserves_case_and_compact_query_retrieves_existing_java_evidence(monkeypatch):
    """모델 출력만 모의한다. 실제 코퍼스·BM25로 검색어 형식의 영향을 확인한다."""
    from pathlib import Path
    from backend.rag.bm25 import BM25, load_chunks
    captured = []
    original = "SQL 삽입 보안약점이 무엇이고, Java 코드에서는 어떻게 조치해야 하나요?"
    compact = "SQL 삽입 Java 보안대책"

    class Model:
        model_name = "fixture/model"
        def with_structured_output(self, schema, method):
            assert schema is llm_adapters._RewrittenQuery and method == "function_calling"
            return self
        def invoke(self, messages, config):
            captured.append(json.loads(messages[-1].content))
            return {"query": compact}

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "create_chat_model", lambda **kw: Model())
    rewrite = llm_adapters.create_workflow_adapters()["query_rewriter"]
    query = rewrite(question=original, current_query=original, task="fix_plan",
                    evidence_reason="Java 조치 근거 부족", retrieval_hits=hits(), rewrite_count=1,
                    runtime=SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=14)}))
    assert len(captured) == 1 and query == compact
    assert captured[0]["question"] == original and captured[0]["current_query"] == original
    assert captured[0]["task"] == "fix_plan" and captured[0]["rewrite_count"] == 1
    searcher = BM25(load_chunks(Path(__file__).resolve().parents[1] / "data/chunks.jsonl"))
    needed = "doc-0691-c00182"
    assert needed not in {cid for cid, _ in searcher.search(original, 5)}
    assert needed in {cid for cid, _ in searcher.search(query, 5)}


@pytest.mark.parametrize("capture", ["0", "1"])
@pytest.mark.parametrize("sufficient", [True, False])
def test_same_trace_records_routing_and_chunk_review_under_capture_policy(
    monkeypatch, recorder, capture, sufficient,
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", capture)
    with tracing.observe("proj3.root") as root:
        root.trace_metadata(execution_id="sample-execution")
        invoke(grade=lambda **_kwargs: review(sufficient))
    results = [value["output"] for name, value in recorder if name == "update"
               and isinstance(value.get("output"), dict)]
    route = next(value for value in results if value.get("routing_decision_status") == "validated")
    grade = next(value for value in results if value.get("evidence_review_status") == "validated")
    assert route["selected_task"] == "fix_plan"
    assert grade["accepted_chunk_refs"] == ["sample-0", "sample-1"]
    assert grade["excluded_chunk_count"] == 1
    assert grade["forwarded_chunk_refs"] == (["sample-0", "sample-1"] if sufficient else [])
    assert grade["forwarded_chunk_count"] == (2 if sufficient else 0)
    assert ("routing_decision" in route) == (capture == "1")
    assert ("evidence_review" in grade) == (capture == "1")
    child = next(value for name, value in recorder if name == "start"
                 and value["name"] == "proj3.graph.supervisor")
    assert child["trace_context"]["trace_id"] == "fixture-trace"


def _writer_with_outputs(monkeypatch, outputs):
    calls = []

    class Model:
        model_name = "fixture/model"
        def with_structured_output(self, schema, method):
            assert schema is llm_adapters._DraftPayload
            return self
        def invoke(self, messages, config):
            calls.append(json.loads(messages[-1].content))
            return outputs[len(calls) - 1]

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "create_chat_model", lambda **kw: Model())
    writer = llm_adapters.create_workflow_adapters()["standard_mapping_agent"]
    state = {"task": "map_standard", "question": "SQL 삽입 조치", "retrieval_hits": hits(),
             "answer_requirements": review()["requirements"]}
    runtime = SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=15)})
    return (lambda: writer(state, runtime=runtime)), calls


def _claim(text, *ids):
    return {"text": text, "citation_ids": list(ids)}


def test_writer_drops_only_claims_citing_outside_candidates(monkeypatch):
    run, calls = _writer_with_outputs(monkeypatch, [{"claims": [
        _claim("바인딩을 사용한다.", "sample-0"),
        _claim("후보에 없는 근거", "sample-0", "doc-9999-c00001"),
    ]}])
    draft = run()
    assert len(calls) == 1
    assert [(c.text, c.citation_ids) for c in draft.claims] == [("바인딩을 사용한다.", ["sample-0"])]


def test_writer_retries_once_when_every_claim_cites_outside_candidates(monkeypatch):
    run, calls = _writer_with_outputs(monkeypatch, [
        {"claims": [_claim("후보에 없는 근거", "doc-9999-c00001")]},
        {"claims": [_claim("값을 쿼리와 분리한다.", "sample-1"), _claim("또 없는 근거", "doc-9999-c00002")]},
    ])
    draft = run()
    assert len(calls) == 2
    assert [c.citation_ids for c in draft.claims] == [["sample-1"]]


def test_writer_still_fails_when_retry_also_cites_only_outside_candidates(monkeypatch):
    bad = {"claims": [_claim("후보에 없는 근거", "doc-9999-c00001")]}
    run, calls = _writer_with_outputs(monkeypatch, [bad, bad])
    with pytest.raises(ValueError, match="DRAFT_CITED_UNKNOWN_CHUNK"):
        run()
    assert len(calls) == 2


@pytest.mark.parametrize("question,reason", [
    ("2014년 기준에서 자바 쿼리는 어떻게 고쳐?", "SCOPE_YEAR_NOT_IN_EVIDENCE"),
    ("ISO 27001 기준으로 자바 쿼리는 어떻게 고쳐?", "SCOPE_IDENTIFIER_NOT_IN_EVIDENCE"),
])
def test_scope_mismatch_after_grading_never_reaches_writer(question, reason):
    result, seen = invoke(question=question)
    assert result["status"] == "no_result" and not result.get("__interrupt__")
    assert result["evidence_reason"] == reason
    assert not any(name in {"writer", "standard", "remediation", "verify"} for name, _ in seen)


def test_task_locked_by_server_skips_router_and_keeps_requested_task():
    def router(**kw):
        raise AssertionError("업무가 고정된 호출은 분류 모델을 부르지 않는다")
    result, seen = invoke(router=router, locked=True)
    assert result["task"] == "map_standard" and result["requested_task"] == "map_standard"
    assert result["routing_decision"] == {"task": "map_standard", "reason": "TASK_LOCKED_BY_SERVER"}
    assert not any(name == "route" for name, _ in seen)
    assert result.get("__interrupt__")
