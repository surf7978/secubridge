"""llm.embed의 순서 정렬·개수 확인·재시도 상한·데모 모드 차단만 검사한다. 실제 모델은 호출하지 않는다."""
from types import SimpleNamespace

import httpx
import openai
import pytest

from backend.services import llm


class FakeEmbeddings:
    def __init__(self, fail: int = 0, drop: bool = False):
        self.fail, self.drop, self.calls = fail, drop, 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls <= self.fail:
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://example.test"))
        data = [SimpleNamespace(index=i, embedding=[float(i), 1.0]) for i in range(len(kwargs["input"]))][::-1]
        if self.drop:
            data = data[1:]
        usage = SimpleNamespace(prompt_tokens=5, model_extra={"cost": 1e-07})
        return SimpleNamespace(model=kwargs["model"], usage=usage, data=data)


@pytest.fixture
def fake(monkeypatch):
    def make(**kw) -> FakeEmbeddings:
        emb = FakeEmbeddings(**kw)
        monkeypatch.setattr(llm, "DEMO_MODE", False)
        monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
        monkeypatch.setattr(llm, "_client", lambda timeout: SimpleNamespace(embeddings=emb))
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
        return emb
    return make


def test_demo_mode_refuses_real_call(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", True)
    with pytest.raises(RuntimeError, match="DEMO_MODE_REPLAY_NOT_IMPLEMENTED"):
        llm.embed(["x"], model="m")


def test_vectors_follow_input_order(fake):
    fake()
    out = llm.embed(["a", "b", "c"], model="voyageai/voyage-4")
    assert out["vectors"] == [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0]]
    assert (out["model"], out["prompt_tokens"], out["cost_usd"], out["attempts"]) == ("voyageai/voyage-4", 5, 1e-07, 1)


def test_count_mismatch_is_explicit(fake):
    fake(drop=True)
    with pytest.raises(RuntimeError, match="EMBEDDING_COUNT_MISMATCH"):
        llm.embed(["a", "b"], model="m")


def test_gives_up_after_three_attempts(fake):
    emb = fake(fail=99)
    with pytest.raises(openai.APIConnectionError):
        llm.embed(["a"], model="m")
    assert emb.calls == 3


class _VoyageResponse:
    def __init__(self, status_code, body):
        self.status_code, self._body = status_code, body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=httpx.Request("POST", "https://example.test"), response=None)

    def json(self):
        return self._body


def test_voyage_key_sends_voyage_models_to_voyage_api_in_input_order(monkeypatch):
    calls = []

    def post(url, *, json, headers, timeout):
        calls.append((url, json, headers["Authorization"]))
        return _VoyageResponse(200, {"data": [{"index": 1, "embedding": [1.0]}, {"index": 0, "embedding": [0.0]}],
                                     "usage": {"total_tokens": 4}})

    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-key")
    monkeypatch.setattr(llm, "_client", lambda timeout: pytest.fail("OpenRouter를 부르면 안 된다"))
    monkeypatch.setattr(httpx, "post", post)
    out = llm.embed(["a", "b"], model="voyageai/voyage-4")
    assert out == {"vectors": [[0.0], [1.0]], "model": "voyageai/voyage-4", "prompt_tokens": 4,
                   "cost_usd": None, "attempts": 1}
    assert calls == [("https://api.voyageai.com/v1/embeddings", {"model": "voyage-4", "input": ["a", "b"]},
                      "Bearer voyage-key")]


def test_voyage_key_does_not_redirect_other_models(fake, monkeypatch):
    emb = fake()
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-key")
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: pytest.fail("Voyage를 부르면 안 된다"))
    assert llm.embed(["a"], model="openai/text-embedding-3-small")["attempts"] == 1
    assert emb.calls == 1


def test_voyage_retries_transient_errors_but_not_client_errors(monkeypatch):
    statuses = iter([503, 200])
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-key")
    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: _VoyageResponse(
        next(statuses), {"data": [{"index": 0, "embedding": [0.5]}]}))
    assert llm.embed(["a"], model="voyageai/voyage-4")["attempts"] == 2

    calls = []
    def bad(*_a, **_k):
        calls.append(1)
        return _VoyageResponse(401, {})
    monkeypatch.setattr(httpx, "post", bad)
    with pytest.raises(httpx.HTTPStatusError):
        llm.embed(["a"], model="voyageai/voyage-4")
    assert len(calls) == 1


def test_voyage_count_mismatch_is_explicit(monkeypatch):
    monkeypatch.setattr(llm, "DEMO_MODE", False)
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-key")
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: _VoyageResponse(200, {"data": [{"index": 0, "embedding": [0.5]}]}))
    with pytest.raises(RuntimeError, match="EMBEDDING_COUNT_MISMATCH"):
        llm.embed(["a", "b"], model="voyageai/voyage-4")
