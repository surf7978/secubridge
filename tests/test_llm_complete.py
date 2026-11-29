"""llm.complete의 데모 모드 차단·키 확인·재시도 상한·반환 형식만 검사한다. 실제 모델은 호출하지 않는다."""
from types import SimpleNamespace

import httpx
import openai
import pytest

from backend.services import llm


class FakeCompletions:
    def __init__(self, fail: int):
        self.fail, self.calls = fail, 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls <= self.fail:
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://example.test"))
        usage = SimpleNamespace(prompt_tokens=11, completion_tokens=1, model_extra={"cost": 2e-06})
        return SimpleNamespace(model=kwargs["model"], usage=usage,
                               choices=[SimpleNamespace(message=SimpleNamespace(content="7"))])


class AlwaysFailCompletions:
    def __init__(self, error):
        self.error, self.calls = error, 0

    def create(self, **kwargs):
        self.calls += 1
        raise self.error


def fake_provider_error(monkeypatch, error):
    completions = AlwaysFailCompletions(error)
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setattr(llm, "_client", lambda timeout: SimpleNamespace(
        chat=SimpleNamespace(completions=completions),
    ))
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    return completions


@pytest.fixture
def fake(monkeypatch):
    def make(fail: int) -> FakeCompletions:
        comp = FakeCompletions(fail)
        monkeypatch.setattr(llm, "DEMO_MODE", False)
        monkeypatch.setattr(llm, "_client", lambda timeout: SimpleNamespace(chat=SimpleNamespace(completions=comp)))
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
        return comp
    return make


def test_demo_mode_refuses_real_call(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", True)
    with pytest.raises(RuntimeError, match="DEMO_MODE_REPLAY_NOT_IMPLEMENTED"):
        llm.complete([{"role": "user", "content": "x"}], model="m")


def test_missing_key_is_explicit(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    llm._client.cache_clear()
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY_REQUIRED"):
        llm._client(30.0)


def test_returns_text_usage_and_reported_cost(fake):
    comp = fake(fail=0)
    out = llm.complete([{"role": "user", "content": "x"}], model="openai/gpt-4o-mini")
    assert comp.calls == 1
    assert (out["text"], out["model"], out["prompt_tokens"], out["completion_tokens"], out["cost_usd"], out["attempts"]) == \
        ("7", "openai/gpt-4o-mini", 11, 1, 2e-06, 1)


def test_retries_transient_error_then_succeeds(fake):
    comp = fake(fail=2)
    assert llm.complete([{"role": "user", "content": "x"}], model="m")["attempts"] == 3
    assert comp.calls == 3


def test_gives_up_after_three_attempts(fake):
    comp = fake(fail=99)
    with pytest.raises(openai.APIConnectionError):
        llm.complete([{"role": "user", "content": "x"}], model="m")
    assert comp.calls == 3  # 상수(MAX_RETRIES)가 아니라 숫자와 비교해야 상한 변경을 잡는다


@pytest.mark.parametrize(
    ("kind", "expected_status"),
    [("rate_limit", 429), ("timeout", None)],
)
def test_rate_limit_and_timeout_retry_three_times_then_propagate_original(
    monkeypatch, recorder, kind, expected_status,
):
    request = httpx.Request("POST", "https://example.test")
    if kind == "rate_limit":
        response = httpx.Response(
            429, request=request,
            json={"error": {"message": "SYNTHETIC_PROVIDER_ERROR_BODY"}},
        )
        error = openai.RateLimitError(
            "SYNTHETIC_PROVIDER_ERROR_BODY", response=response, body=response.json(),
        )
    else:
        error = openai.APITimeoutError(request=request)

    comp = fake_provider_error(monkeypatch, error)
    with pytest.raises(type(error)) as raised:
        llm.complete([], model="fixture/model", timeout=0.01)

    assert raised.value is error
    assert comp.calls == 3
    metadata = [
        value.get("metadata", {}) for event, value in recorder
        if event == "update" and "metadata" in value
    ]
    assert any(
        row.get("result_status") == "error"
        and row.get("failure_stage") == "provider_request"
        and row.get("error_type") == type(error).__name__
        and row.get("provider_http_status") == expected_status
        for row in metadata
    )
    assert "SYNTHETIC_PROVIDER_ERROR_BODY" not in repr(recorder)


def test_credit_budget_402_fails_once_without_retry_or_error_body_in_trace(
    monkeypatch, recorder,
):
    request = httpx.Request("POST", "https://example.test")
    response = httpx.Response(
        402, request=request,
        json={"error": {"message": "SYNTHETIC_PROVIDER_ERROR_BODY"}},
    )
    error = openai.APIStatusError(
        "SYNTHETIC_PROVIDER_ERROR_BODY", response=response, body=response.json(),
    )
    comp = fake_provider_error(monkeypatch, error)

    with pytest.raises(openai.APIStatusError) as raised:
        llm.complete([], model="fixture/model")

    assert raised.value is error
    assert comp.calls == 1
    metadata = [
        value.get("metadata", {}) for event, value in recorder
        if event == "update" and "metadata" in value
    ]
    assert any(
        row.get("result_status") == "error"
        and row.get("failure_stage") == "provider_request"
        and row.get("error_type") == "APIStatusError"
        and row.get("provider_http_status") == 402
        for row in metadata
    )
    assert "SYNTHETIC_PROVIDER_ERROR_BODY" not in repr(recorder)


def test_comparison_zdr_and_optional_temperature(fake, monkeypatch):
    comp = fake(fail=0)
    captured = {}
    original = comp.create
    def create(**kwargs):
        captured.update(kwargs)
        return original(**kwargs)
    monkeypatch.setattr(comp, "create", create)
    result = llm.complete([{"role": "user", "content": "fixture"}], model="m",
                          temperature=None, max_retries=0, require_zdr=True)
    assert "temperature" not in captured
    assert captured["extra_body"]["provider"] == {"zdr": True, "allow_fallbacks": False}
    assert result["attempts"] == 1


def test_comparison_no_retry_does_not_change_existing_default(fake):
    comp = fake(fail=99)
    with pytest.raises(openai.APIConnectionError):
        llm.complete([], model="m", max_retries=0)
    assert comp.calls == 1
    comp = fake(fail=99)
    with pytest.raises(openai.APIConnectionError):
        llm.complete([], model="m")
    assert comp.calls == 3


def test_comparison_preserves_budget_and_attempt_tracing(fake, recorder):
    comp = fake(fail=99)
    usage = llm.LLMRunUsage(max_attempts=1)
    with pytest.raises(llm.LLMCallBudgetExceeded):
        llm.complete([], model="m", run_usage=usage, max_retries=2, require_zdr=True)
    assert comp.calls == 1
    assert usage.snapshot()["attempts"] == 1
    starts = [values for event, values in recorder if event == "start"]
    assert any(row["name"] == "proj3.llm.complete.attempt" for row in starts)
    updates = [values.get("metadata", {}) for event, values in recorder if event == "update"]
    assert any(row.get("failure_stage") == "request_budget" for row in updates)


@pytest.mark.parametrize("limit", [-1, 3, True])
def test_comparison_invalid_retry_limit_never_calls_provider(fake, limit):
    comp = fake(fail=0)
    with pytest.raises(ValueError, match="RETRY_LIMIT_INVALID"):
        llm.complete([], model="m", max_retries=limit)
    assert comp.calls == 0


def test_complete_records_comparison_settings_and_preserves_actual_usage(fake, recorder, monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    comp = fake(fail=1)
    settings = {"prompt_version": "compare-v2", "graph_version": "graph-v1",
                "neo4j_requested": False, "deep_agent_requested": False}
    result = llm.complete([{"role": "user", "content": "DO_NOT_EXPORT"}],
                          model="fixture/model", phase="model_selection",
                          comparison_metadata={**settings, "input": "DO_NOT_EXPORT"})
    assert comp.calls == result["attempts"] == 2
    updates = [value["metadata"] for event, value in recorder if event == "update" and "metadata" in value]
    assert any(all(row.get(key) == value for key, value in settings.items()) for row in updates)
    assert any(row.get("requested_model") == "fixture/model" and row.get("retry_count") == 1 for row in updates)
    generation_inputs = [value["input"] for event, value in recorder if event == "update" and "input" in value]
    assert any(
        payload.get("messages") == [{"role": "user", "content": "DO_NOT_EXPORT"}]
        for payload in generation_inputs
    )
    assert all("DO_NOT_EXPORT" not in repr(row) for row in updates)


@pytest.mark.parametrize("settings", [{"max_tokens": "large"}, {"neo4j_requested": "false"}, []])
def test_complete_invalid_comparison_settings_never_call_provider(fake, recorder, settings):
    comp = fake(fail=0)
    with pytest.raises(ValueError, match="COMPARISON_METADATA_INVALID"):
        llm.complete([], model="fixture/model", comparison_metadata=settings)
    assert comp.calls == 0
    assert not any(event == "start" and row["name"] == "proj3.llm.complete.attempt" for event, row in recorder)


def test_complete_comparison_settings_work_without_tracing(fake, monkeypatch):
    from backend.services import langfuse_service
    comp = fake(fail=0)
    monkeypatch.setattr(langfuse_service, "get_client", lambda: None)
    result = llm.complete([], model="fixture/model", comparison_metadata={"graph_version": "v1"})
    assert comp.calls == result["attempts"] == 1

def test_complete_default_blocks_content_but_keeps_usage(fake, recorder):
    fake(fail=1)
    result = llm.complete([{"role": "user", "content": "PRIVATE_INPUT"}], model="fixture/model")
    updates = [value for event, value in recorder if event == "update"]
    assert all(not ({"input", "output"} & row.keys()) for row in updates)
    assert "PRIVATE_INPUT" not in repr(recorder)
    assert result["attempts"] == 2 and result["prompt_tokens"] == 11
    assert any(row.get("usage_details", {}).get("input") == 11 for row in updates)


def test_complete_opt_in_preserves_per_attempt_content(fake, recorder, monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "1")
    fake(fail=1)
    result = llm.complete([{"role": "user", "content": "EXPLICIT_TRACE_INPUT"}], model="fixture/model")
    inputs = [value["input"] for event, value in recorder if event == "update" and "input" in value]
    outputs = [value["output"] for event, value in recorder if event == "update" and "output" in value]
    assert len(inputs) == 2 and len(outputs) == 1
    assert all(row["messages"][0]["content"] == "EXPLICIT_TRACE_INPUT" for row in inputs)
    assert outputs[0][0]["message"]["content"] == "7"
    assert result["attempts"] == 2 and result["cost_usd"] == 2e-06
