from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend.graph import llm_adapters
from backend.graph.multi_agent_contracts import (
    RemediationRecheckReview,
    StandardEvidenceReview,
)
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash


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


def _standard_review():
    return {
        "applicable_requirements": [{
            "statement": "Use bound parameters for SQL values.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "unconfirmed": [],
    }


def _remediation_review():
    return {
        "code_specific_analysis_available": True,
        "candidate_fixes": [{
            "recommendation": "Bind the input as a PreparedStatement parameter.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "retest_items": [{
            "check": "Confirm the query uses a bound parameter for the input value.",
            "evidence_chunk_ids": ["synthetic-g4-c00001"],
        }],
        "unconfirmed": [],
    }


def _state():
    hits = _hits()
    return {
        "task": "fix_plan",
        "question": "How should Java SQL injection be prevented?",
        "code_snippet": "String id = input;",
        "retrieval_hits": hits,
        "retrieval_hash": retrieval_snapshot_hash(hits),
    }


def test_adapters_send_only_role_specific_payloads_and_disable_content_capture(monkeypatch):
    calls = []
    deep_agent_calls = []
    responses = iter([StandardEvidenceReview.model_validate(_standard_review())])

    def invoke(schema, **kwargs):
        calls.append((schema, kwargs))
        return next(responses)

    def run_deep_agent(state, *, runtime, standard_evidence):
        deep_agent_calls.append((state, runtime, standard_evidence))
        return RemediationRecheckReview.model_validate(_remediation_review())

    monkeypatch.setattr(llm_adapters, "_invoke_structured", invoke)
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "run_g4_remediation_deep_agent", run_deep_agent)
    adapters = llm_adapters.create_g4_subagent_adapters()
    state = _state()
    runtime = SimpleNamespace(context={"demo_request": {}})
    standard = adapters["standard_evidence_agent"](state, runtime=runtime)
    remediation = adapters["remediation_recheck_agent"](
        state, runtime=runtime, standard_evidence=standard,
    )

    first_payload = calls[0][1]["payload"]
    second_state, second_runtime, second_evidence = deep_agent_calls[0]
    assert "code_snippet" not in first_payload
    assert "analysis_memo" not in first_payload
    assert second_state["code_snippet"] == state["code_snippet"]
    assert second_state["retrieval_hash"] == state["retrieval_hash"]
    assert second_evidence == standard
    assert calls[0][1]["capture_content"] is False
    assert calls[0][1]["runtime"] is runtime
    assert second_runtime is runtime
    assert remediation["candidate_fixes"]


def test_demo_remediation_replays_the_g4_record_without_running_deep_agent(monkeypatch):
    calls = []

    def invoke(schema, **kwargs):
        calls.append((schema, kwargs))
        return RemediationRecheckReview.model_validate(_remediation_review())

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", True)
    monkeypatch.setattr(llm_adapters, "_invoke_structured", invoke)
    monkeypatch.setattr(
        llm_adapters, "run_g4_remediation_deep_agent",
        lambda *_args, **_kwargs: pytest.fail("demo mode must replay, not invoke Deep Agent"),
    )
    adapter = llm_adapters.create_g4_subagent_adapters()["remediation_recheck_agent"]
    state = _state()
    result = adapter(
        state,
        runtime=SimpleNamespace(context={"demo_request": {}}),
        standard_evidence=_standard_review(),
    )

    assert result["candidate_fixes"]
    assert calls[0][0] is RemediationRecheckReview
    assert calls[0][1]["prompt_name"] == "g4_remediation_recheck"
    assert calls[0][1]["replay_context"]["retrieval_hash"] == state["retrieval_hash"]


def test_output_contract_rejects_duplicate_ids_and_extra_fields():
    duplicate = _standard_review()
    duplicate["applicable_requirements"][0]["evidence_chunk_ids"] = [
        "synthetic-g4-c00001", "synthetic-g4-c00001",
    ]
    with pytest.raises(ValueError):
        StandardEvidenceReview.model_validate(duplicate)

    unexpected = _standard_review()
    unexpected["unexpected"] = "not allowed"
    with pytest.raises(ValueError):
        StandardEvidenceReview.model_validate(unexpected)


def test_demo_mode_without_recorded_subagent_output_fails_closed(monkeypatch):
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", True)
    monkeypatch.setattr(llm_adapters, "replay_demo_output", lambda *_args: None)
    monkeypatch.setattr(
        llm_adapters, "create_chat_model",
        lambda **_kwargs: pytest.fail("demo mode must not call a provider"),
    )
    adapter = llm_adapters.create_g4_subagent_adapters()["standard_evidence_agent"]

    with pytest.raises(ValueError, match="G4_SUBAGENT_DEMO_RECORDING_REQUIRED"):
        adapter(
            _state(),
            runtime=SimpleNamespace(context={"demo_source": "recorded", "demo_request": {}}),
        )


@pytest.mark.parametrize(("role", "expected"), [
    (None, "openai/gpt-4o-mini"),
    ("verify", "openai/gpt-4o-mini"),
    ("fix_plan", "openai/gpt-4o-mini"),
    ("g4_standard_evidence", "google/gemini-3.1-flash-lite"),
    ("g4_remediation_recheck", "google/gemini-2.5-flash-lite"),
    ("deep_agent", "google/gemini-2.5-flash-lite"),
])
def test_role_model_selection_preserves_common_model(monkeypatch, role, expected):
    import langchain_openai
    from backend.services import llm

    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("OPENROUTER_CHAT_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("OPENROUTER_STANDARD_MODEL", "google/gemini-3.1-flash-lite")
    monkeypatch.setenv("OPENROUTER_DEEP_AGENT_MODEL", "google/gemini-2.5-flash-lite")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **options: options)
    options = llm.create_chat_model(role=role, max_tokens=500)
    assert options["model"] == expected
    assert options["max_tokens"] == 500
    assert options["max_retries"] == 0
    assert options["extra_body"] == {
        "usage": {"include": True},
        "provider": {"zdr": True, "allow_fallbacks": False},
    }


@pytest.mark.parametrize("role", ["g4_standard_evidence", "g4_remediation_recheck", "deep_agent"])
def test_empty_role_model_falls_back_to_common_model(monkeypatch, role):
    import langchain_openai
    from backend.services import llm

    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("OPENROUTER_CHAT_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("OPENROUTER_STANDARD_MODEL", " ")
    monkeypatch.delenv("OPENROUTER_DEEP_AGENT_MODEL", raising=False)
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **options: options)
    assert llm.create_chat_model(role=role)["model"] == "openai/gpt-4o-mini"


def test_standard_adapter_passes_its_role_to_model_factory(monkeypatch):
    from backend.services.llm import LLMRunUsage
    captured = {}

    class Model:
        model_name = "fixture-standard-model"

        def with_structured_output(self, schema, method):
            return self

        def invoke(self, messages, config):
            return StandardEvidenceReview.model_validate(_standard_review())

    def create_model(**options):
        captured.update(options)
        return Model()

    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "create_chat_model", create_model)
    result = llm_adapters.create_g4_subagent_adapters()["standard_evidence_agent"](
        _state(), runtime=SimpleNamespace(context={"workflow_run_usage": LLMRunUsage(max_attempts=9)}),
    )
    assert captured["role"] == "g4_standard_evidence"
    assert result["applicable_requirements"]
