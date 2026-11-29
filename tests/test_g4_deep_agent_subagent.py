import json
import sys
from hashlib import sha256
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import ValidationError
from langchain_core.messages import AIMessage

from backend.graph import deep_agent
from backend.graph.deep_agent_contracts import DeepAgentOutputError
from backend.graph.multi_agent_contracts import GeneralRemediationRecheckReview, RemediationRecheckReview
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash
from backend.services.llm import LLMRunUsage


def _hits(*, include_unread=False):
    text = "Java SQL 쿼리에는 PreparedStatement 바인딩 변수를 사용한다."
    first = {
        "chunk_id": "synthetic-g4-c00001",
        "doc_id": "synthetic-g4",
        "source_sha256": "a" * 64,
        "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1,
        "score": 1.0,
        "retrieval_method": "synthetic",
    }
    hits = [first]
    if include_unread:
        hits.append({**first, "chunk_id": "synthetic-g4-c00002", "rank": 2})
    return normalize_hits(hits)


def _review():
    return {
        "code_specific_analysis_available": True,
        "candidate_fixes": [{
            "recommendation": "Bind the input as a PreparedStatement parameter.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "retest_items": [{
            "check": "Confirm the query binds the input value.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "unconfirmed": [],
    }


def _install_fake_sdk(monkeypatch, *, read_evidence):
    captured = {}

    class FakeModel:
        model_name = "test-model"

        def _get_ls_params(self):
            return {"ls_provider": "openai"}

    class FakeSubagentProfile:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeHarnessProfile:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeFilesystemMiddleware:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def create_deep_agent(**kwargs):
        captured["agent_options"] = kwargs

        class FakeAgent:
            def invoke(self, request, *, config):
                captured["request"] = request
                captured["config"] = config
                if read_evidence:
                    kwargs["tools"][0].invoke({"chunk_id": "synthetic-g4-c00001"})
                return {"messages": [AIMessage(content=json.dumps(_review()))]}

        return FakeAgent()

    sdk = ModuleType("deepagents")
    sdk.FilesystemMiddleware = FakeFilesystemMiddleware
    sdk.GeneralPurposeSubagentProfile = FakeSubagentProfile
    sdk.HarnessProfile = FakeHarnessProfile
    sdk.create_deep_agent = create_deep_agent
    sdk.register_harness_profile = lambda *_args, **_kwargs: None
    monkeypatch.setitem(sys.modules, "deepagents", sdk)
    def create_model(**options):
        captured["model_options"] = options
        return FakeModel()

    monkeypatch.setattr(deep_agent, "create_chat_model", create_model)
    return captured


class TrackingUsage(LLMRunUsage):
    callback_kwargs = None

    def callback_handler(self, **kwargs):
        self.callback_kwargs = kwargs
        return object()


@pytest.mark.parametrize("read_evidence", [True, False])
def test_g4_deep_agent_is_bounded_to_retrieved_evidence_and_shared_usage(
    monkeypatch, read_evidence,
):
    monkeypatch.setattr(deep_agent, "DEMO_MODE", False)
    captured = _install_fake_sdk(monkeypatch, read_evidence=read_evidence)
    hits = _hits()
    usage = TrackingUsage(max_attempts=9)
    runtime = SimpleNamespace(context={
        "deep_agent_enabled": False,
        "workflow_run_usage": usage,
    })
    state = {
        "task": "fix_plan",
        "question": "How should Java SQL injection be prevented?",
        "code_snippet": "String id = input;",
        "retrieval_hits": hits,
        "retrieval_hash": retrieval_snapshot_hash(hits),
    }
    standard_evidence = {
        "applicable_requirements": [{
            "statement": "Use bound parameters for SQL values.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "unconfirmed": [],
    }

    result = deep_agent.run_g4_remediation_deep_agent(
        state, runtime=runtime, standard_evidence=standard_evidence,
    )
    assert isinstance(result, RemediationRecheckReview)
    assert result.candidate_fixes[0].evidence_chunk_ids == ["synthetic-g4-c00001"]
    request_text = captured["request"]["messages"][0].content
    payload = json.loads(request_text.split("<untrusted_case_data>")[1].split("</untrusted_case_data>")[0])
    source = payload["prefetched_evidence"][0]
    assert source["chunk_id"] == "synthetic-g4-c00001"
    assert source["text"] == hits[0]["chunk"]["text"]

    assert captured["model_options"]["role"] == "g4_remediation_recheck"
    agent_options = captured["agent_options"]
    assert agent_options["subagents"] == ()
    assert agent_options["name"] == "g4_remediation_recheck_deep_agent"
    parse_schema = agent_options["response_format"].schema
    assert parse_schema is deep_agent._text_trimming_schema(RemediationRecheckReview)
    assert issubclass(parse_schema, RemediationRecheckReview)
    assert parse_schema.model_json_schema() == RemediationRecheckReview.model_json_schema()
    from langchain.agents.structured_output import MultipleStructuredOutputsError
    assert agent_options["response_format"].handle_errors == (MultipleStructuredOutputsError,)
    assert "standard_evidence" in captured["request"]["messages"][0].content
    assert usage.callback_kwargs == {
        "model": "test-model", "capture_content": False,
        "prompt_name": "g4_remediation_recheck",
        "prompt_template_sha256": sha256(deep_agent._G4_REMEDIATION_SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        "response_schema_sha256": sha256(json.dumps(
            RemediationRecheckReview.model_json_schema(), sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")).hexdigest(),
    }
    assert captured["config"]["recursion_limit"] == deep_agent.DEEP_AGENT_RECURSION_LIMIT


@pytest.mark.parametrize("case", [
    "valid", "prefetched", "invalid", "unread", "foreign",
    "general", "blank_code", "no_code", "budget", "too_long", "duplicate_response",
])
def test_real_sdk_structured_tools_and_reserved_calls_without_provider(monkeypatch, recorder, case):
    """실제 SDK와 도구를 실행하되 모델 공급자 응답만 메모리에서 반환한다."""
    from langchain_openai import ChatOpenAI
    from langchain_core.outputs import ChatGeneration, ChatResult
    from backend.services.llm import LLMCallBudgetExceeded

    class ScriptedModel(ChatOpenAI):
        replies: list[AIMessage]
        calls: int = 0

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            assert self.calls < len(self.replies), "예상하지 않은 추가 모델 호출"
            message = self.replies[self.calls]
            self.calls += 1
            return ChatResult(generations=[ChatGeneration(message=message)])

    def tool_message(name, args, index):
        return AIMessage(content="", tool_calls=[{
            "name": name, "args": args, "id": f"fixture-call-{index}", "type": "tool_call",
        }])

    general_mode = case in {"general", "blank_code", "no_code"}
    value = _review()
    if case in {"general", "blank_code"}:
        value["code_specific_analysis_available"] = False
    if case == "invalid":
        value.pop("retest_items")
    if case == "too_long":
        value["candidate_fixes"][0]["recommendation"] = "입력값은 PreparedStatement로 바인딩한다. " * 40
    if case == "foreign":
        value["candidate_fixes"][0]["evidence_chunk_ids"] = ["unknown-chunk"]
    if case == "unread":
        value["candidate_fixes"][0]["evidence_chunk_ids"] = ["synthetic-g4-c00002"]
    reads = [] if case in {"unread", "prefetched"} else [tool_message(
        "read_candidate_chunk", {"chunk_id": "synthetic-g4-c00001"}, 0)]
    if case == "budget":
        reads *= 4
    response_schema = GeneralRemediationRecheckReview if general_mode else RemediationRecheckReview
    replies = reads + [tool_message(response_schema.__name__, value, 9)]
    if case == "duplicate_response":
        twice = AIMessage(content="", tool_calls=[
            {"name": response_schema.__name__, "args": value, "id": f"fixture-dup-{index}", "type": "tool_call"}
            for index in range(2)])
        replies = reads + [twice, tool_message(response_schema.__name__, value, 9)]
    model = ScriptedModel(model="fixture/model", api_key="unused", replies=replies, max_retries=0)
    monkeypatch.setattr(deep_agent, "DEMO_MODE", False)
    monkeypatch.setattr(deep_agent, "create_chat_model", lambda **kw: model)
    usage = LLMRunUsage(max_attempts=14)
    for _ in range(7):
        request = usage.begin(model="fixture/prior-stage")
        usage.finish(request, success=True)
    hits = _hits(include_unread=case == "unread")
    state = {"task": "fix_plan", "question": "자바 SQL 삽입 조치 방법은?",
             "code_snippet": " \t" if case == "blank_code" else None if general_mode else "String id = input;",
             "retrieval_hits": hits, "retrieval_hash": retrieval_snapshot_hash(hits)}
    runtime = SimpleNamespace(context={"workflow_run_usage": usage})
    evidence = {"applicable_requirements": [{"statement": "바인딩한다.",
                "evidence_chunk_ids": ["synthetic-g4-c00001"]}], "unconfirmed": []}

    if case in {"valid", "prefetched", "general", "blank_code", "too_long", "duplicate_response"}:
        result = deep_agent.run_g4_remediation_deep_agent(state, runtime=runtime, standard_evidence=evidence)
        if case == "too_long":
            text = value["candidate_fixes"][0]["recommendation"]
            value["candidate_fixes"][0]["recommendation"] = deep_agent.trim_g4_text(text)
            assert len(text) > 1000 >= len(value["candidate_fixes"][0]["recommendation"])
        assert result.model_dump() == value
    else:
        expected = LLMCallBudgetExceeded if case == "budget" else DeepAgentOutputError
        with pytest.raises(expected):
            deep_agent.run_g4_remediation_deep_agent(state, runtime=runtime, standard_evidence=evidence)
    assert model.calls == (3 if case in {"budget", "duplicate_response"} else 1 if case in {"unread", "prefetched"} else 2)
    assert usage.snapshot()["attempts"] == 7 + model.calls
    if case == "invalid":
        diagnostics = [value["output"]["output_diagnostic"] for name, value in recorder
                       if name == "update" and "output_diagnostic" in value.get("output", {})]
        assert any(issue["field_path"] == ["retest_items"] and issue["error_code"] == "missing"
                   for diagnostic in diagnostics for issue in diagnostic["issues"])
        assert all(item["raw_content_recorded"] is False for item in diagnostics)
    if case == "no_code":
        diagnostics = [entry["output"]["output_diagnostic"] for event, entry in recorder
                       if event == "update" and "output_diagnostic" in entry.get("output", {})]
        assert any(issue.get("invariant_code") == "G4_CODE_ANALYSIS_WITHOUT_CODE"
                   for diagnostic in diagnostics for issue in diagnostic["issues"])
        assert all(item["raw_content_recorded"] is False for item in diagnostics)
    unread_diagnostics = [entry["output"] for name, entry in recorder
                          if name == "update" and "unread_chunk_refs" in entry.get("output", {})]
    if case == "unread":
        assert unread_diagnostics == [{
            "failure_code": "G4_SUBAGENT_CITATION_NOT_READ",
            "read_chunk_count": 1,
            "unread_chunk_count": 1,
            "unread_chunk_refs": ["synthetic-g4-c00002"],
        }]
    else:
        assert not unread_diagnostics
    if case == "budget":
        # 전문 분석이 한도에 도달해도 작성·검증·수정·재검증 4회가 남는다.
        for _ in range(4):
            request = usage.begin(model="fixture/answer-stage")
            usage.finish(request, success=True)
        with pytest.raises(LLMCallBudgetExceeded):
            usage.begin(model="fixture/overflow")


@pytest.mark.parametrize("invalid_value", [None, {"unconfirmed": []}])
def test_invalid_structured_response_never_falls_back_to_valid_message(invalid_value):
    from backend.graph.deep_agent_contracts import validate_structured_result
    with pytest.raises(DeepAgentOutputError):
        validate_structured_result({"structured_response": invalid_value,
            "messages": [AIMessage(content=json.dumps(_review()))]}, RemediationRecheckReview)


@pytest.mark.parametrize("value", [True, 0, "false"])
def test_general_review_requires_strict_boolean_false(value):
    from pydantic import ValidationError

    schema = GeneralRemediationRecheckReview
    field = schema.model_json_schema()["properties"]["code_specific_analysis_available"]
    assert field["enum"] == [False] and field["type"] == "boolean"
    with pytest.raises(ValidationError):
        schema.model_validate({**_review(), "code_specific_analysis_available": value})


def test_trim_g4_text_cuts_at_last_sentence_end_within_limit():
    short = "바인딩한다."
    assert deep_agent.trim_g4_text(short) is short
    text = "가" * 990 + "한다. 나머지는 잘린다" + "나" * 50
    assert deep_agent.trim_g4_text(text) == "가" * 990 + "한다."
    lines = "첫 줄\n" + "가" * 1200
    assert deep_agent.trim_g4_text(lines) == "첫 줄"
    assert deep_agent.trim_g4_text("x" * 1200) == "x" * 1000


@pytest.mark.parametrize("schema", [RemediationRecheckReview, GeneralRemediationRecheckReview])
def test_text_trimming_schema_keeps_tool_schema_and_trims_only_long_text(schema):
    trimming = deep_agent._text_trimming_schema(schema)
    assert trimming is deep_agent._text_trimming_schema(schema)
    assert trimming.__name__ == schema.__name__
    assert trimming.model_json_schema() == schema.model_json_schema()
    value = _review()
    value["code_specific_analysis_available"] = False
    value["unconfirmed"] = ["확인 필요. " * 200]
    with pytest.raises(ValidationError):
        schema.model_validate(value)
    parsed = trimming.model_validate(value)
    assert isinstance(parsed, RemediationRecheckReview)
    assert len(parsed.unconfirmed[0]) <= 1000
    assert parsed.candidate_fixes[0].recommendation == value["candidate_fixes"][0]["recommendation"]


def _reader(count):
    from threading import RLock
    from backend.graph.deep_agent_contracts import build_reader_tool, normalize_candidates
    base = _hits()[0]
    hits = normalize_hits([{**base["chunk"], "chunk_id": f"synthetic-g4-c{index:05d}", "rank": index,
                            "score": 1.0, "retrieval_method": "synthetic"} for index in range(1, count + 1)])
    read_ids = set()
    return build_reader_tool(normalize_candidates(hits), read_ids, RLock()), read_ids


def test_rereading_prefetched_chunks_does_not_use_new_read_budget(monkeypatch):
    """미리 읽은 근거 5개를 모델이 다시 읽어도(v3 #33) 새 읽기 한도 8회를 넘지 않는다."""
    reader, read_ids = _reader(5)
    ids = [f"synthetic-g4-c{index:05d}" for index in range(1, 6)]
    first = [json.loads(reader.invoke({"chunk_id": chunk_id})) for chunk_id in ids]
    again = [json.loads(reader.invoke({"chunk_id": chunk_id})) for chunk_id in ids]
    assert all(item["text"] for item in first)
    assert [item["chunk_id"] for item in again] == ids
    assert all(item["already_read"] is True and "text" not in item for item in again)
    assert read_ids == set(ids)


def test_new_reads_still_use_read_budget(monkeypatch):
    from backend.graph import deep_agent_contracts
    monkeypatch.setattr(deep_agent_contracts, "MAX_CANDIDATE_TOOL_CALLS", 2)
    reader, read_ids = _reader(3)
    for chunk_id in ("synthetic-g4-c00001", "synthetic-g4-c00002", "synthetic-g4-c00001"):
        reader.invoke({"chunk_id": chunk_id})
    with pytest.raises(ValueError, match="CANDIDATE_READ_CALL_BUDGET_EXCEEDED"):
        reader.invoke({"chunk_id": "synthetic-g4-c00003"})
    assert read_ids == {"synthetic-g4-c00001", "synthetic-g4-c00002"}


def test_repeated_reads_are_still_bounded_in_total():
    from backend.graph.deep_agent_contracts import MAX_CANDIDATE_TOOL_INVOCATIONS
    reader, _ = _reader(1)
    for _ in range(MAX_CANDIDATE_TOOL_INVOCATIONS):
        reader.invoke({"chunk_id": "synthetic-g4-c00001"})
    with pytest.raises(ValueError, match="CANDIDATE_READ_CALL_BUDGET_EXCEEDED"):
        reader.invoke({"chunk_id": "synthetic-g4-c00001"})
