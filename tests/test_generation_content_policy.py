"""Content export is off by default for every generation recording path."""
from types import SimpleNamespace
from uuid import uuid4
import pytest
from backend.services import langfuse_service as service, llm

@pytest.mark.parametrize("flag", [None, "", "0", "true", "false", "invalid"])
def test_generation_content_is_fail_closed(monkeypatch, flag):
    if flag is None: monkeypatch.delenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", raising=False)
    else: monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", flag)
    calls = []
    observation = service.Observation(SimpleNamespace(update=lambda **values: calls.append(values)))
    assert not observation.generation_io(input_payload="PRIVATE_INPUT", output_payload="PRIVATE_OUTPUT")
    assert calls == []
    assert observation.generation_metadata(provider="openrouter", requested_model="fixture/model", result_status="success")
    assert observation.usage(input_tokens=3, output_tokens=2, total_tokens=5)
    assert "PRIVATE" not in repr(calls)
    assert any(row.get("usage_details", {}).get("total") == 5 for row in calls)

def test_explicit_opt_in_preserves_content_and_metadata_boundary(monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    calls = []
    observation = service.Observation(SimpleNamespace(update=lambda **values: calls.append(values)))
    assert observation.generation_io(input_payload="PRIVATE_INPUT", output_payload="PRIVATE_OUTPUT")
    assert observation.comparison_metadata({"graph_version": "v1", "input": "NOT_METADATA"})
    assert calls[0] == {"input": "PRIVATE_INPUT", "output": "PRIVATE_OUTPUT"}
    assert calls[1]["metadata"] == {"graph_version": "v1"}
    assert "NOT_METADATA" not in repr(calls)

@pytest.mark.parametrize("enabled", [False, True])
def test_chat_model_callback_respects_content_policy_and_usage(monkeypatch, recorder, enabled):
    from langchain_core.messages import HumanMessage, AIMessage
    from langchain_core.outputs import LLMResult, ChatGeneration
    if enabled: monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    calls = []
    def start(*args, **kwargs):
        return service.Observation(SimpleNamespace(trace_id="fixture-trace", id="fixture-span", update=lambda **values: calls.append(values), end=lambda: None))
    monkeypatch.setattr(service, "start_observation", start)
    usage = llm.LLMRunUsage(max_attempts=1)
    callback = usage.callback_handler(
        model="fixture/model", prompt_name="verify",
        prompt_template_sha256="a" * 64, response_schema_sha256="b" * 64,
    )
    run_id = uuid4()
    callback.on_chat_model_start({}, [[HumanMessage(content="PRIVATE_INPUT")]], run_id=run_id)
    response = LLMResult(generations=[[ChatGeneration(message=AIMessage(content="PRIVATE_OUTPUT", usage_metadata={"input_tokens": 3, "output_tokens": 2, "total_tokens": 5}))]])
    callback.on_llm_end(response, run_id=run_id)
    if enabled:
        assert "PRIVATE_INPUT" in repr(calls) and "PRIVATE_OUTPUT" in repr(calls)
    else:
        assert "PRIVATE_INPUT" not in repr(calls) and "PRIVATE_OUTPUT" not in repr(calls)
        assert all(not ({"input", "output"} & row.keys()) for row in calls)
    summary = usage.snapshot()
    assert summary["attempts"] == 1 and summary["successful_requests"] == 1
    assert summary["prompt_tokens"] == 3 and summary["completion_tokens"] == 2


@pytest.mark.parametrize("capture_content", [True, False])
def test_callback_records_role_contract_and_policy_without_content(monkeypatch, capture_content):
    from langchain_core.messages import HumanMessage, AIMessage
    from langchain_core.outputs import LLMResult, ChatGeneration
    updates = []
    monkeypatch.setattr(service, "start_observation", lambda *a, **k: service.Observation(
        SimpleNamespace(trace_id="trace", id="span", end=lambda: None,
                        update=lambda **values: updates.append(values))))
    usage = llm.LLMRunUsage(max_attempts=1)
    callback = usage.callback_handler(
        model="fixture/model", capture_content=capture_content, prompt_name="verify",
        prompt_template_sha256="a" * 64, response_schema_sha256="b" * 64,
    )
    run_id = uuid4()
    callback.on_chat_model_start({}, [[HumanMessage(content="PRIVATE_INPUT")]], run_id=run_id)
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(
        content="PRIVATE_OUTPUT", usage_metadata={"input_tokens": 3, "output_tokens": 2,
                                                  "total_tokens": 5}))]]), run_id=run_id)
    metadata = updates[-1]["metadata"]
    assert metadata["prompt_name"] == "verify"
    assert metadata["prompt_template_sha256"] == "a" * 64
    assert metadata["response_schema_sha256"] == "b" * 64
    assert metadata["input_message_count"] == 1
    assert metadata["input_characters"] > 0 and metadata["output_characters"] > 0
    assert metadata["content_capture"] == ("disabled" if capture_content else "restricted")
    assert "PRIVATE" not in repr(updates)
    assert usage.snapshot()["attempts"] == 1


@pytest.mark.parametrize("flag", [None, "0", "true", "1"])
def test_workflow_review_export_is_scoped_and_opt_in(monkeypatch, recorder, flag):
    if flag is None:
        monkeypatch.delenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", raising=False)
    else:
        monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", flag)
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "0")
    with service.observe("proj3.root") as parent:
        parent.trace_metadata(execution_id="execution-1", run_id="run-1", query_id="query-1")
        with service.observe("proj3.graph.verify_draft") as child:
            assert child.graph_node_result(node_name="verify_draft", result_status="success",
                verification_valid=False, verification_reason="SYNTHETIC_REVIEW_REASON",
                draft_id="draft-1", draft_claims=[{"text": "SYNTHETIC_DRAFT", "citation_ids": ["chunk-1"]}],
                code_snippet="PRIVATE_CODE")
    outputs = [value["output"] for name, value in recorder if name == "update"
               and value.get("output", {}).get("node_name") == "verify_draft"]
    result = outputs[-1]
    assert result["code_present"] is True and result["code_characters"] == len("PRIVATE_CODE")
    assert ("draft_claims" in result) == (flag == "1")
    assert ("verification_reason" in result) == (flag == "1")
    assert "PRIVATE_CODE" not in repr(recorder)
    assert not any("SYNTHETIC_DRAFT" in repr(value.get("metadata"))
                   or "SYNTHETIC_REVIEW_REASON" in repr(value.get("metadata"))
                   for name, value in recorder if name == "update")
    assert any(value.get("metadata", {}).get("execution_id") == "execution-1"
               for name, value in recorder if name == "update")
    child_start = next(value for name, value in recorder if name == "start" and value["name"] == "proj3.graph.verify_draft")
    assert child_start["trace_context"] == {"trace_id": "fixture-trace", "parent_span_id": "fixture-span"}
