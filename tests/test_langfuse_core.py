import json
import subprocess
import sys
from threading import Event
from types import SimpleNamespace as Row
import pytest
from backend.services import langfuse_service as service


def test_specialist_record_preserves_status_when_review_is_invalid(recorder):
    with service.observe("proj3.graph.g4_standard_evidence_agent") as span:
        assert span.graph_node_result(
            node_name="g4_standard_evidence_agent", result_status="partial",
            failure_code="G4_SUBAGENT_OUTPUT_INVALID",
            specialist_review={"unexpected": "DO_NOT_EXPORT"},
        )
    output = next(value["output"] for name, value in recorder
                  if name == "update" and "output" in value)
    assert output["specialist_review_status"] == "invalid"
    assert output["failure_code"] == "G4_SUBAGENT_OUTPUT_INVALID"
    assert "specialist_review" not in output
    assert "DO_NOT_EXPORT" not in repr(recorder)


def test_unread_candidate_citation_failure_is_not_silently_dropped(recorder):
    with service.observe("proj3.graph.g4_remediation_recheck_agent") as span:
        assert span.graph_node_result(
            node_name="g4_remediation_recheck_agent", result_status="partial",
            failure_code="G4_SUBAGENT_CITATION_NOT_READ",
            multi_agent_status="invalid_output",
            multi_agent_error_type="G4_SUBAGENT_CITATION_NOT_READ",
        )
    output = next(value["output"] for name, value in recorder
                  if name == "update" and "output" in value)
    assert output["failure_code"] == "G4_SUBAGENT_CITATION_NOT_READ"
    assert output["multi_agent_error_type"] == "G4_SUBAGENT_CITATION_NOT_READ"


def test_specialist_reference_limit_is_explicit_and_does_not_change_review(
    monkeypatch, recorder,
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", "0")
    review = {"applicable_requirements": [
        {"statement": f"기준 {index}",
         "evidence_chunk_ids": [f"chunk-{index}-a", f"chunk-{index}-b"]}
        for index in range(12)
    ], "unconfirmed": []}
    with service.observe("proj3.graph.g4_standard_evidence_agent") as span:
        assert span.graph_node_result(
            node_name="g4_standard_evidence_agent", result_status="success",
            specialist_review=review,
        )
    output = next(value["output"] for name, value in recorder
                  if name == "update" and "output" in value)
    assert output["specialist_review_citation_count"] == 24
    assert len(output["specialist_review_citation_refs"]) == 20
    assert output["specialist_review_refs_truncated"] is True
    assert len(review["applicable_requirements"]) == 12
    assert "specialist_review" not in output


def test_disabled_does_not_read_dotenv_or_initialize_sdk(monkeypatch):
    monkeypatch.setattr(service, "load_dotenv", lambda *a, **k: pytest.fail("read dotenv"))
    assert service.get_client() is None



@pytest.mark.parametrize("url", ["", "http://server.test", "https://u@server.test", "https://server.test/path"])
def test_invalid_config_never_initializes_sdk(monkeypatch, url):
    import langfuse
    monkeypatch.setenv("LANGFUSE_ENABLED", "1")
    monkeypatch.setenv("LANGFUSE_BASE_URL", url)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "fixture-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "fixture-secret")
    monkeypatch.setattr(service, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(langfuse, "Langfuse", lambda **kw: pytest.fail("created SDK"))
    assert service.get_client() is None



def test_nested_result_and_exception_are_preserved_without_content(recorder):
    @service.traced("proj3.test", kind="retriever")
    def search():
        return ["DO_NOT_EXPORT"]
    with service.observe("proj3.root"):
        assert search() == ["DO_NOT_EXPORT"]
        assert not any(name == "flush" for name, _ in recorder)
    assert service.flush_observations()
    with pytest.raises(ValueError, match="DO_NOT_EXPORT"):
        with service.observe("proj3.error"):
            raise ValueError("DO_NOT_EXPORT")
    assert "DO_NOT_EXPORT" not in repr(recorder)
    assert all(value == (None, None, None) for name, value in recorder if name == "exit")
    child = next(value for name, value in recorder if name == "start" and value["name"] == "proj3.test")
    assert child["trace_context"] == {"trace_id": "fixture-trace", "parent_span_id": "fixture-span"}



def test_real_sdk_parent_relationship_without_network(monkeypatch):
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter, provider = InMemorySpanExporter(), TracerProvider()
    client = Langfuse(public_key="pk-lf-offline-test", secret_key="sk-lf-offline-test",
                      tracer_provider=provider, span_exporter=exporter)
    monkeypatch.setattr(service, "get_client", lambda: client)
    try:
        tracer = provider.get_tracer("automatic-test")
        with tracer.start_as_current_span("external"):
            with service.observe("proj3.parent"):
                with tracer.start_as_current_span("automatic-middle"):
                    with service.observe("proj3.child", kind="retriever"):
                        pass
        provider.force_flush()
        spans = {span.name: span for span in exporter.get_finished_spans()}
        assert spans["proj3.parent"].parent is None
        assert spans["proj3.child"].parent.span_id == spans["proj3.parent"].context.span_id
        assert spans["proj3.child"].context.trace_id == spans["proj3.parent"].context.trace_id
    finally:
        client.shutdown()



def test_usage_records_reported_values_and_rejects_invalid_values(recorder):
    with service.observe("proj3.llm", kind="generation", model="fixture/model") as span:
        assert span.usage(input_tokens=4, output_tokens=2, cost_usd=0.01)
        for value in (-1, True, float("nan"), float("inf"), 10**1000):
            assert not span.usage(cost_usd=value)
        assert not span.usage(input_tokens=True)
    assert any(value.get("usage_details") == {"input": 4, "output": 2}
               for name, value in recorder if name == "update")


def test_trace_metadata_accepts_only_sha256_retrieval_hash(recorder):
    with service.observe("proj3.deep_agent.eval") as span:
        assert span.trace_metadata(
            run_id="run-1",
            experiment_id="deep-agent-on-off-v1",
            condition_id="deep_agent_on",
            phase="multi_agent_eval",
            query_id="a" * 24,
            retrieval_hash="b" * 64,
            is_official_evaluation=False,
        )
        assert not span.trace_metadata(
            experiment_id="deep-agent-on-off-v1",
            condition_id="deep_agent_on",
            retrieval_hash="question text",
        )
    metadata = next(value["metadata"] for name, value in recorder if name == "update")
    assert metadata["retrieval_hash"] == "b" * 64
    assert "question text" not in repr(recorder)


def test_graph_node_records_bounded_deep_agent_skip_reason(recorder):
    with service.observe("proj3.graph.deep_agent") as span:
        assert span.graph_node_result(
            node_name="deep_agent",
            result_status="skipped",
            deep_agent_status="skipped",
            deep_agent_attempts=0,
            deep_agent_skip_reason="CODE_SNIPPET_MISSING",
        )
        recorded = len(recorder)
        assert not span.graph_node_result(
            node_name="deep_agent",
            result_status="skipped",
            deep_agent_status="skipped",
            deep_agent_attempts=0,
            deep_agent_skip_reason=["unexpected"],
        )
        assert len(recorder) == recorded
    metadata = next(
        value["metadata"] for event, value in recorder
        if event == "update" and "graph_deep_agent_skip_reason" in value.get("metadata", {})
    )
    assert metadata["graph_deep_agent_skip_reason"] == "CODE_SNIPPET_MISSING"


def test_verifier_output_contract_failure_code_is_traceable(recorder):
    with service.observe("proj3.graph.verify_draft") as span:
        assert span.graph_node_result(
            node_name="verify_draft",
            result_status="partial",
            node_status="no_result",
            failure_code="VERIFIER_OUTPUT_INVALID",
            verification_valid=False,
        )
    metadata = next(
        value["metadata"] for event, value in recorder
        if event == "update" and value.get("metadata", {}).get("graph_node_name")
        == "verify_draft"
    )
    assert metadata["graph_failure_code"] == "VERIFIER_OUTPUT_INVALID"


def test_g4_subagent_trace_records_allowlisted_mode_role_and_attempts(recorder):
    with service.observe("proj3.graph.g4_standard_evidence_agent") as span:
        assert span.trace_metadata(
            experiment_id="g4-multi-agent-orchestration",
            condition_id="g4-multi-agent",
            phase="workflow_runtime",
            retrieval_hash="a" * 64,
            orchestration_mode="g4_multi_agent",
            subagent_role="standard_evidence",
        )
        assert not span.trace_metadata(
            orchestration_mode="untrusted mode",
            subagent_role="raw prompt text",
        )
        assert span.graph_node_result(
            node_name="g4_standard_evidence_agent",
            result_status="success",
            multi_agent_status="evidence_mapped",
            multi_agent_attempts=1,
            multi_agent_llm_attempts=2,
        )
        assert not span.graph_node_result(
            node_name="g4_standard_evidence_agent",
            result_status="success",
            multi_agent_attempts=True,
        )

    metadata = next(
        value["metadata"] for event, value in recorder
        if event == "update" and value.get("metadata", {}).get("graph_node_name")
        == "g4_standard_evidence_agent"
    )
    assert metadata["graph_multi_agent_status"] == "evidence_mapped"
    assert metadata["graph_multi_agent_attempts"] == 1
    assert metadata["graph_multi_agent_llm_attempts"] == 2
    assert "raw prompt text" not in repr(recorder)


def test_workflow_root_records_bounded_multi_agent_failure_summary(recorder):
    with service.observe("proj3.remediation.workflow") as span:
        assert span.workflow_result(
            final_status="no_result",
            result_status="partial",
            failure_code="G4_SUBAGENT_BUDGET_EXCEEDED",
            multi_agent_status="budget_exceeded",
            multi_agent_attempts=1,
            multi_agent_error_type="G4_SUBAGENT_BUDGET_EXCEEDED",
        )
        recorded = len(recorder)
        assert not span.workflow_result(
            final_status="no_result",
            result_status="partial",
            multi_agent_attempts=True,
        )
        assert len(recorder) == recorded

    metadata = next(
        value["metadata"] for event, value in recorder
        if event == "update" and "workflow_multi_agent_status" in value.get("metadata", {})
    )
    assert metadata["workflow_failure_code"] == "G4_SUBAGENT_BUDGET_EXCEEDED"
    assert metadata["workflow_multi_agent_status"] == "budget_exceeded"
    assert metadata["workflow_multi_agent_attempts"] == 1
    assert metadata["workflow_multi_agent_error_type"] == "G4_SUBAGENT_BUDGET_EXCEEDED"



@pytest.mark.parametrize("failure", ["start", "update", "exit", "flush"])
def test_sdk_failures_do_not_change_business_result(monkeypatch, failure):
    def broken(*a, **k):
        raise RuntimeError("DO_NOT_EXPORT")
    class Context:
        def __enter__(self):
            return Row(update=broken if failure == "update" else lambda **kw: None)
        def __exit__(self, *args):
            if failure == "exit": broken()
    monkeypatch.setattr(service, "get_client", lambda: Row(
        start_as_current_observation=broken if failure == "start" else lambda **kw: Context(),
        flush=broken if failure == "flush" else lambda: None))
    @service.traced("proj3.test")
    def business(): return [1]
    assert business() == [1]



def test_slow_flush_is_bounded_and_single_flight(monkeypatch):
    entered, release = Event(), Event()
    def send():
        entered.set()
        release.wait()
    monkeypatch.setattr(service, "_pending", None)
    monkeypatch.setattr(service, "get_client", lambda: Row(flush=send))
    try:
        assert not service.flush_observations(timeout=0.001)
        assert entered.wait(1)
        pending = service._pending
        assert not service.flush_observations(timeout=0.001)
        assert service._pending is pending
    finally:
        release.set()
    assert pending[0].wait(1)


def test_comparison_metadata_keeps_settings_without_exporting_content(recorder):
    values = {"prompt_version": "compare-v1", "graph_version": "graph-v1",
              "requested_model": "fixture/model", "returned_model": "fixture/model",
              "provider": "fixture", "finish_reason": "stop", "max_tokens": 64,
              "retry_count": 0, "neo4j_requested": False, "deep_agent_requested": True}
    with service.observe("proj3.comparison.test") as span:
        assert span.comparison_metadata({**values, "input": "DO_NOT_EXPORT"})
    metadata = next(value["metadata"] for event, value in recorder if event == "update")
    assert metadata == values
    assert "DO_NOT_EXPORT" not in repr(recorder)


@pytest.mark.parametrize("key,value", [
    ("requested_model", 123), ("returned_model", False), ("provider", 1),
    ("finish_reason", []), ("prompt_version", True), ("graph_version", 1),
    ("requested_model", ""), ("graph_version", "unsafe value"),
    ("max_tokens", "large"), ("max_tokens", 0), ("max_tokens", -1),
    ("max_tokens", True), ("max_tokens", 1.5),
    ("retry_count", -1), ("retry_count", "0"), ("retry_count", False),
    ("neo4j_requested", "false"), ("neo4j_requested", 0),
    ("deep_agent_requested", "true"), ("deep_agent_requested", 1),
])
def test_comparison_metadata_rejects_invalid_fields_without_partial_update(recorder, key, value):
    with service.observe("proj3.comparison.test") as span:
        assert span.comparison_metadata({"graph_version": "before"})
        recorded = len(recorder)
        assert span.comparison_metadata({"graph_version": "after", key: value}) is False
        assert len(recorder) == recorded


@pytest.mark.parametrize("value", [None, [], "invalid"])
def test_comparison_metadata_requires_dictionary(recorder, value):
    with service.observe("proj3.comparison.test") as span:
        assert span.comparison_metadata(value) is False
    assert not any(event == "update" for event, _ in recorder)


def test_comparison_metadata_preserves_optional_none_and_zero_retry(recorder):
    with service.observe("proj3.comparison.test") as span:
        assert span.comparison_metadata({"graph_version": None, "retry_count": 0})
    metadata = next(value["metadata"] for event, value in recorder if event == "update")
    assert metadata == {"retry_count": 0}


@pytest.mark.parametrize("enabled", [False, True])
def test_graph_diagnosis_preserves_failed_draft_links_without_changing_result(recorder, monkeypatch, enabled):
    from backend.graph.build import _observed
    if enabled:
        monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    reason = "PRIVATE_REASON" * 110
    state = {"draft": {"draft_id": "draft-1", "claims": [
        {"text": "PRIVATE_CLAIM", "citation_ids": ["doc-1-c1"]}]}}
    result = {"status": "no_result", "draft": {}, "citations": [],
              "failure_reason": "verification_failed",
              "verification_result": {"valid": False, "reason": reason}}
    calls = []
    def node(value):
        calls.append(value)
        return result
    assert _observed("verification_failed", node)(state) is result
    assert calls == [state]
    output = [v["output"] for event, v in recorder if event == "update" and "output" in v][-1]
    assert output["draft_id"] == "draft-1" and output["claim_count"] == 1
    assert output["claim_citations"] == [["doc-1-c1"]]
    assert output["result_status"] == "partial" and output["decision_outcome"] == "rejected"
    assert output["verification_reason_characters"] == len(reason)
    assert output["verification_reason_capture"] == ("enabled" if enabled else "disabled")
    if enabled:
        assert output["verification_reason"] == reason[:1200]
    else:
        assert "PRIVATE_REASON" not in repr(recorder)
    assert "PRIVATE_CLAIM" not in repr(recorder)
    assert not any("PRIVATE_REASON" in repr(v.get("metadata"))
                   for event, v in recorder if event == "update")


def test_child_records_inherit_only_allowed_provenance(recorder, monkeypatch):
    with service.observe("proj3.root") as root:
        root.trace_metadata(run_id="run-1", query_id="case-2", git_commit="a" * 40)
        root._metadata["private"] = "PRIVATE_INPUT"
        with service.observe("proj3.graph.verify_draft") as child:
            assert child._metadata["query_id"] == "case-2"
            assert child._metadata["run_id"] == "run-1"
            assert "private" not in child._metadata
        monkeypatch.setattr(service, "get_client", lambda: Row(start_observation=lambda **kw: Row(
            trace_id="trace", id="span", update=lambda **kw: None)))
        child = service.start_observation("proj3.llm.chat_model.attempt", parent=root)
        assert child._metadata["git_commit"] == "a" * 40
        assert child._metadata["query_id"] == "case-2"
        assert "private" not in child._metadata


@pytest.mark.parametrize("code", [
    "DRAFT_UNCHANGED", "REWRITTEN_QUERY_UNCHANGED",
    "REWRITTEN_QUERY_INVALID", "REWRITTEN_QUERY_REPEATED",
])
def test_unchanged_guard_failure_code_is_preserved(recorder, code):
    with service.observe("proj3.graph.no_result") as span:
        assert span.graph_node_result(node_name="no_result", result_status="partial", failure_code=code)
    assert any(v.get("metadata", {}).get("graph_failure_code") == code
               for event, v in recorder if event == "update")


@pytest.mark.parametrize("payload", [
    '{"valid":"DO_NOT_EXPORT","reason":123,"DO_NOT_EXPORT":"DO_NOT_EXPORT"}',
    '```json\n{"valid":true,"reason":"DO_NOT_EXPORT"}\n```',
    '{"reason":"DO_NOT_EXPORT"}',
])
def test_output_failure_preserves_diagnostics_without_payload(recorder, payload):
    from pydantic import ValidationError
    from backend.graph.llm_adapters import _VerificationDecision
    with pytest.raises(ValidationError) as failure:
        _VerificationDecision.model_validate_json(payload)
    original = failure.value.errors(include_context=False, include_url=False)
    assert service.record_output_failure(
        _VerificationDecision, failure.value, origin="backend.graph.llm_adapters._invoke_structured")
    details = [value["output"]["output_diagnostic"] for name, value in recorder
               if name == "update" and "output_diagnostic" in value.get("output", {})]
    detail = details[-1]
    assert detail["issue_count"] == len(original)
    assert {issue["error_code"] for issue in detail["issues"]} == {issue["type"] for issue in original}
    assert detail["expected_fields"] == [
        "citation_number", "claim_number", "issues", "kind", "reason", "requirement", "valid",
    ]
    assert detail["raw_content_recorded"] is False
    assert "DO_NOT_EXPORT" not in repr(recorder)
    if "bool_type" in {issue["type"] for issue in original}:
        assert {"field_path": ["valid"], "error_code": "bool_type", "actual_type": "str"} in detail["issues"]


def test_output_failure_survives_wrapping_without_duplicate_export(recorder):
    from pydantic import ValidationError
    from backend.graph.multi_agent_contracts import RemediationRecheckReview
    from backend.graph.deep_agent_contracts import validate_structured_result, DeepAgentOutputError
    from langchain_core.messages import AIMessage
    with service.observe("proj3.test.root"):
        with pytest.raises(DeepAgentOutputError) as failure:
            validate_structured_result({"messages": [AIMessage(content='{"candidate_fixes":[]}') ]}, RemediationRecheckReview)
    assert isinstance(failure.value.__cause__, ValidationError)
    assert service.record_output_failure(None, failure.value, origin="backend.graph.multi_agent_flow._failure")
    details = [value["output"]["output_diagnostic"] for name, value in recorder
               if name == "update" and "output_diagnostic" in value.get("output", {})]
    assert len(details) == 1
    assert details[0]["schema_name"] == "RemediationRecheckReview"
    assert ["code_specific_analysis_available"] in [item["field_path"] for item in details[0]["issues"]]
    child = next(value for name, value in recorder if name == "start" and value["name"] == "proj3.validation.output")
    assert child["trace_context"] == {"trace_id": "fixture-trace", "parent_span_id": "fixture-span"}


def test_output_failure_logging_outage_does_not_replace_original_error(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("DO_NOT_EXPORT")
    monkeypatch.setattr(service, "observe", broken)
    assert service.record_output_failure(None, ValueError("DO_NOT_EXPORT"),
        origin="backend.graph.multi_agent_flow._failure") is False


@pytest.mark.parametrize("case", ["empty", "duplicate", "too_long"])
def test_output_failure_preserves_known_rule_and_limit(recorder, case):
    from pydantic import ValidationError
    from backend.graph.multi_agent_contracts import RemediationRecheckReview
    payload = {"code_specific_analysis_available": True, "candidate_fixes": [],
               "retest_items": [], "unconfirmed": []}
    if case != "empty":
        payload["candidate_fixes"] = [{"recommendation": "DO_NOT_EXPORT" if case == "duplicate" else "x" * 1001,
                                      "evidence_chunk_ids": ["fixture-1", "fixture-1"] if case == "duplicate" else ["fixture-1"]}]
    with pytest.raises(ValidationError) as failure:
        RemediationRecheckReview.model_validate(payload)
    assert service.record_output_failure(RemediationRecheckReview, failure.value,
        origin="backend.graph.deep_agent_contracts.validate_structured_result")
    detail = next(value["output"]["output_diagnostic"] for name, value in reversed(recorder)
                  if name == "update" and "output_diagnostic" in value.get("output", {}))
    issue = detail["issues"][0]
    if case == "too_long":
        assert issue["field_path"] == ["candidate_fixes", 0, "recommendation"]
        assert issue["constraints"]["max_length"] == 1000
    else:
        assert issue["invariant_code"] == {"empty": "G4_REMEDIATION_REVIEW_EMPTY",
                                           "duplicate": "G4_DUPLICATE_EVIDENCE_CHUNK_ID"}[case]
    assert "DO_NOT_EXPORT" not in repr(recorder)


def test_raw_user_and_session_attributes_propagate_to_root_and_child():
    script = r'''
import json
from langfuse import Langfuse
from langfuse._client.attributes import LangfuseOtelSpanAttributes as A
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from backend.services import langfuse_service as service
exporter, provider = InMemorySpanExporter(), TracerProvider()
client = Langfuse(public_key="pk-lf-offline-test", secret_key="sk-lf-offline-test",
                  tracer_provider=provider, span_exporter=exporter)
service.get_client = lambda: client
try:
    with service.observe("proj3.identity.root"):
        with service.trace_attributes(user_id="raw-user-id", session_id="raw-execution-id"):
            with service.observe("proj3.identity.child"):
                pass
    provider.force_flush()
    spans = {span.name: span for span in exporter.get_finished_spans()}
    print(json.dumps({name: {
        "parent": span.parent.span_id if span.parent else None,
        "span_id": span.context.span_id,
        "user_id": span.attributes.get(A.TRACE_USER_ID),
        "session_id": span.attributes.get(A.TRACE_SESSION_ID),
    } for name, span in spans.items()}))
finally:
    client.shutdown()
'''
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    spans = json.loads(completed.stdout.splitlines()[-1])
    assert set(spans) == {"proj3.identity.root", "proj3.identity.child"}
    for span in spans.values():
        assert span["user_id"] == "raw-user-id"
        assert span["session_id"] == "raw-execution-id"
    assert spans["proj3.identity.child"]["parent"] == spans["proj3.identity.root"]["span_id"]


def test_evaluation_score_is_numeric_and_attached_to_trace(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "get_client", lambda: Row(create_score=lambda **kw: calls.append(kw)))
    assert service.create_evaluation_score(
        trace_id="a" * 32,
        name="rrf_recall_at_5",
        value=0.75,
        run_id="run-1",
        query_id="Q001",
        dataset_sha256="b" * 64,
        retrieval_method="rrf",
    )
    assert calls == [{
        "trace_id": "a" * 32,
        "name": "rrf_recall_at_5",
        "value": 0.75,
        "data_type": "NUMERIC",
        "environment": "local",
        "metadata": {
            "run_id": "run-1",
            "query_id": "Q001",
            "dataset_sha256": "b" * 64,
            "evaluator_version": "retrieval-metrics-v1",
            "retrieval_method": "rrf",
        },
    }]
    assert not service.create_evaluation_score(
        trace_id="a" * 32,
        name="raw-question-text",
        value=0.75,
        run_id="run-1",
        query_id="Q001",
        dataset_sha256="b" * 64,
        retrieval_method="rrf",
    )
    assert len(calls) == 1


def test_evaluation_score_failure_is_non_blocking(monkeypatch):
    def fail(**_kwargs):
        raise RuntimeError("DO_NOT_EXPORT")

    monkeypatch.setattr(service, "get_client", lambda: Row(create_score=fail))
    assert not service.create_evaluation_score(
        trace_id="a" * 32,
        name="rrf_mrr",
        value=0.5,
        run_id="run-1",
        query_id="Q001",
        dataset_sha256="b" * 64,
        retrieval_method="rrf",
    )


def test_api_workflow_keeps_memory_derived_content_out_of_traces(monkeypatch, recorder):
    from backend.main import _invoke_workflow

    monkeypatch.setenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", "1")
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    sentinel = "SYNTHETIC_PRIVATE_MEMORY_VALUE"

    class Graph:
        def invoke(self, command, *, config, context):
            with service.observe("proj3.llm.chat_model.attempt", kind="generation") as generation:
                generation.generation_io(input_payload=sentinel, output_payload=sentinel)
            with service.observe("proj3.graph.verify_draft") as step:
                step.graph_node_result(
                    node_name="verify_draft", result_status="success",
                    verification_valid=True, verification_reason=sentinel,
                    draft_claims=[{"text": sentinel, "citation_ids": ["doc-1-c1"]}],
                    claim_citations=[["doc-1-c1"]],
                )
            return {"status": "drafted", "__interrupt__": [True], "citations": ["doc-1-c1"]}

    kwargs = {"config": {}, "execution_id": "fixture", "user_id": "fixture-user",
              "route": "remediation_answer"}
    _invoke_workflow(Graph(), {}, context={"memory_context": sentinel, "memory_count": 1}, **kwargs)
    assert sentinel not in repr(recorder)
    assert any(entry.get("output", {}).get("claim_citations") == [["doc-1-c1"]]
               for kind, entry in recorder if kind == "update" and isinstance(entry.get("output"), dict))
    assert any(entry.get("metadata", {}).get("memory_count") == 1
               for kind, entry in recorder if kind == "update")

    recorder.clear()
    _invoke_workflow(Graph(), {}, context={}, **kwargs)
    assert sentinel in repr(recorder)
