"""역할별 모델 혼합·모델별 호출 설정(docs/specs/model-mix-oss.md AC)."""
import json

import pytest

from backend.services import llm

OSS, MINI = "openai/gpt-oss-120b", "openai/gpt-4.1-mini"
PROFILE = {OSS: {
    "provider": {"order": ["cerebras", "groq"], "only": ["cerebras", "groq"], "allow_fallbacks": True,
                 "require_parameters": True},
    "reasoning": {"effort": "low"},
    "role_reasoning": {"fix_plan": {"effort": "medium"}},
    "max_tokens_multiplier": 2,
    "structured_output": "json_schema",
}}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_CHAT_MODEL", OSS)
    monkeypatch.delenv("LLM_HEDGE_S", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL_PROFILES", raising=False)
    monkeypatch.delenv("OPENROUTER_EVIDENCE_MODEL", raising=False)
    llm._parsed_model_profiles.cache_clear()


def test_without_profiles_behaves_as_before():
    model = llm.create_chat_model(max_tokens=700, role="fix_plan")
    assert model.extra_body == {"usage": {"include": True}, "provider": {"zdr": True, "allow_fallbacks": False}}
    assert model.max_tokens == 700
    assert llm.structured_output_method(OSS) == "function_calling"


def test_profile_applies_provider_reasoning_tokens_and_method(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL_PROFILES", json.dumps(PROFILE))
    writer = llm.create_chat_model(max_tokens=700, role="fix_plan")
    verifier = llm.create_chat_model(max_tokens=500, role="verify")
    assert writer.extra_body["reasoning"] == {"effort": "medium"}
    assert verifier.extra_body["reasoning"] == {"effort": "low"}
    assert writer.max_tokens == 1400 and verifier.max_tokens == 1000
    assert writer.extra_body["provider"] == {"allow_fallbacks": True, "order": ["cerebras", "groq"],
                                             "only": ["cerebras", "groq"], "require_parameters": True, "zdr": True}
    assert llm.structured_output_method(OSS) == "json_schema"


def test_evidence_role_uses_its_own_model_without_oss_profile(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL_PROFILES", json.dumps(PROFILE))
    monkeypatch.setenv("OPENROUTER_EVIDENCE_MODEL", MINI)
    grader = llm.create_chat_model(max_tokens=1800, role="evidence")
    assert grader.model_name == MINI
    assert grader.max_tokens == 1800 and "reasoning" not in grader.extra_body
    assert grader.extra_body["provider"] == {"zdr": True, "allow_fallbacks": False}
    assert llm.structured_output_method(MINI) == "function_calling"
    assert llm.create_chat_model(role="verify").model_name == OSS


@pytest.mark.parametrize("bad", [
    "not json",
    json.dumps([1]),
    json.dumps({OSS: {"provider": {"zdr": False}}}),
    json.dumps({OSS: {"unknown": 1}}),
    json.dumps({OSS: {"reasoning": {"effort": "extreme"}}}),
    json.dumps({OSS: {"max_tokens_multiplier": 10}}),
    json.dumps({OSS: {"structured_output": "xml"}}),
    json.dumps({OSS: {"provider": {"order": []}}}),
    json.dumps({OSS: {"provider": {"allow_fallbacks": "yes"}}}),
])
def test_invalid_profiles_fail_loudly(monkeypatch, bad):
    monkeypatch.setenv("OPENROUTER_MODEL_PROFILES", bad)
    with pytest.raises(RuntimeError, match="OPENROUTER_MODEL_PROFILES_INVALID"):
        llm.create_chat_model(role="fix_plan")


def test_zdr_is_always_enforced(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL_PROFILES", json.dumps({OSS: {"provider": {"allow_fallbacks": True}}}))
    assert llm.create_chat_model().extra_body["provider"]["zdr"] is True


def test_writer_prompt_includes_quote_rule():
    from backend.graph import llm_adapters
    assert "verbatim" in llm_adapters._QUOTE_RULE
    source = open(llm_adapters.__file__, encoding="utf-8").read()
    assert "system_prompt += _KOREAN_OUTPUT_RULE\n        system_prompt += _QUOTE_RULE" in source
