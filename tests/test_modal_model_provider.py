import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.services import llm


@pytest.fixture
def modal_provider(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("SECU_LLM_PROVIDER", "modal")
    monkeypatch.setenv("MODAL_CHAT_MODEL", "Qwen/Qwen3-8B")
    monkeypatch.setenv("MODAL_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("MODAL_LLM_API_KEY", "test-only")
    llm._modal_client.cache_clear()
    yield
    llm._modal_client.cache_clear()


def test_modal_chat_uses_json_schema_without_openrouter_options(modal_provider, monkeypatch):
    factory = Mock()
    monkeypatch.setitem(sys.modules, "langchain_openai", SimpleNamespace(ChatOpenAI=factory))

    llm.create_chat_model(role="g4_standard_evidence")

    assert llm.structured_output_method("Qwen/Qwen3-8B") == "json_schema"
    assert factory.call_args.kwargs["base_url"] == "https://example.test/v1"
    assert factory.call_args.kwargs["model"] == "Qwen/Qwen3-8B"
    assert factory.call_args.kwargs["extra_body"] == {
        "chat_template_kwargs": {"enable_thinking": False},
    }


def test_modal_complete_uses_modal_client_and_counts_requests(modal_provider, monkeypatch):
    create = Mock(return_value=SimpleNamespace(
        model="Qwen/Qwen3-8B",
        usage=SimpleNamespace(prompt_tokens=7, completion_tokens=2, total_tokens=9),
        choices=[SimpleNamespace(message=SimpleNamespace(content="answer"))],
    ))
    factory = Mock(return_value=SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create),
    )))
    monkeypatch.setattr("openai.OpenAI", factory)
    openrouter = Mock(side_effect=AssertionError("unexpected paid API call"))
    monkeypatch.setattr(llm, "_client", openrouter)
    usage = llm.LLMRunUsage()

    result = llm.complete(
        [{"role": "user", "content": "test"}], model="Qwen/Qwen3-8B",
        run_usage=usage, require_zdr=True,
    )

    assert result["text"] == "answer"
    assert result["cost_usd"] is None
    assert len(usage.snapshot()["requests"]) == 1
    assert factory.call_args.kwargs["base_url"] == "https://example.test/v1"
    assert create.call_args.kwargs["extra_body"] == {
        "chat_template_kwargs": {"enable_thinking": False},
    }
    openrouter.assert_not_called()


def test_missing_modal_key_is_not_replaced_with_openrouter_key(modal_provider, monkeypatch):
    monkeypatch.delenv("MODAL_LLM_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unrelated-test-key")

    assert llm.generation_config_error() == "MODAL_LLM_API_KEY"
    with pytest.raises(RuntimeError, match="MODAL_LLM_API_KEY_REQUIRED"):
        llm.create_chat_model()
