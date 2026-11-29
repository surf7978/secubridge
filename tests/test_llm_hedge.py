"""채팅 요청 hedge 전송 계층. 실제 네트워크·모델 호출 없음."""
import threading
import time

import httpx
import pytest

from backend.services import llm

URL = "https://openrouter.ai/api/v1/chat/completions"


class FakeInner:
    """요청 순서대로 (지연 초, 상태 코드 또는 예외)를 돌려준다."""

    def __init__(self, plan):
        self.plan, self.calls, self.lock = list(plan), 0, threading.Lock()

    def handle_request(self, request):
        with self.lock:
            delay, outcome = self.plan[self.calls]
            self.calls += 1
            index = self.calls
        time.sleep(delay)
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, json={"n": index}, request=request)

    def close(self):
        pass


def send(inner, hedge_s=0.05, url=URL, method="POST"):
    transport = llm._HedgeTransport(hedge_s, inner=inner)
    return transport.handle_request(httpx.Request(method, url, content=b'{"x":1}'))


def test_fast_response_sends_one_request():
    inner = FakeInner([(0.0, 200)])
    assert send(inner).json() == {"n": 1} and inner.calls == 1


def test_slow_first_request_is_hedged_and_faster_copy_wins():
    inner = FakeInner([(0.5, 200), (0.0, 200)])
    assert send(inner).json() == {"n": 2} and inner.calls == 2


def test_first_error_after_hedge_falls_back_to_copy():
    inner = FakeInner([(0.1, httpx.ConnectError("boom")), (0.2, 200)])
    assert send(inner).json() == {"n": 2}


def test_server_error_waits_for_other_and_both_failing_returns_last_status():
    inner = FakeInner([(0.1, 503), (0.2, 200)])
    assert send(inner).status_code == 200
    inner = FakeInner([(0.1, 503), (0.2, 429)])
    assert send(inner).status_code == 429


def test_when_every_copy_fails_the_error_is_raised_not_hidden():
    inner = FakeInner([(0.1, httpx.ConnectError("one")), (0.0, httpx.ConnectError("two"))])
    with pytest.raises(httpx.ConnectError):
        send(inner)
    assert inner.calls == 2


def test_non_chat_requests_pass_through_without_hedge():
    inner = FakeInner([(0.2, 200)])
    assert send(inner, url="https://openrouter.ai/api/v1/embeddings").json() == {"n": 1}
    assert inner.calls == 1


@pytest.mark.parametrize("raw,expected", [("", 0.0), ("6", 6.0), (" 3.5 ", 3.5)])
def test_hedge_seconds_setting(monkeypatch, raw, expected):
    monkeypatch.setenv("LLM_HEDGE_S", raw)
    assert llm._llm_hedge_seconds() == expected


@pytest.mark.parametrize("raw", ["-1", "nan", "fast"])
def test_invalid_hedge_setting_fails_loudly(monkeypatch, raw):
    monkeypatch.setenv("LLM_HEDGE_S", raw)
    with pytest.raises(RuntimeError, match="LLM_HEDGE_S_INVALID"):
        llm._llm_hedge_seconds()


def test_chat_model_uses_hedged_client_only_when_enabled(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("OPENROUTER_CHAT_MODEL", "openai/gpt-4.1-mini")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("LLM_HEDGE_S", raising=False)
    plain = llm.create_chat_model()
    monkeypatch.setenv("LLM_HEDGE_S", "6")
    hedged = llm.create_chat_model()
    assert plain.http_client is None
    assert isinstance(hedged.http_client._transport, llm._HedgeTransport)
    assert hedged.http_client._transport.hedge_s == 6.0
