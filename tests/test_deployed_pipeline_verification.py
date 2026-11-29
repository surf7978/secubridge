"""실제 모델·DB에 연결하지 않고 자동 조회를 검증한다."""
import json
from urllib.parse import parse_qs, urlsplit
import urllib.error
import pytest
from scripts import verify_deployed_pipeline as verifier

TRACE = "a" * 32
VALUES = {"LANGFUSE_BASE_URL": "https://example.invalid", "LANGFUSE_PUBLIC_KEY": "fixture-public",
          "LANGFUSE_SECRET_KEY": "fixture-secret"}
RECORD = {"trace_id": TRACE, "started_at_utc": "2026-11-03T00:31:43+00:00",
          "http_status": 200, "response": {"llm_attempts": 1}, "db": {"verified": True},
          "question_requests": 1, "failure_stage": "langfuse_verification"}


def observation(**values):
    return {"id": "generation", "traceId": TRACE, "type": "GENERATION", "endTime": "done",
            "isRootObservation": True, "model": "fixture/model", "usageDetails": {"total": 12},
            "costDetails": {"total": 0.0001}, **values}


def test_v2_pagination_delay_and_complete_calls():
    urls = []
    responses = iter([{"data": [], "meta": {}},
        {"data": [observation()], "meta": {"cursor": "page two"}},
        {"data": [observation(id="second", isRootObservation=False)], "meta": {}}])
    def fetch(url, **kwargs):
        urls.append(url)
        return 200, {}, next(responses)
    result = verifier.verify_langfuse(VALUES, {**RECORD, "response": {"llm_attempts": 2}}, fetch=fetch, sleep=lambda _: None)
    assert result["verified"] and result["generation_count"] == 2
    assert result["total_tokens"] == 24 and result["total_cost_usd"] == 0.0002
    assert all(urlsplit(u).path == "/api/public/v2/observations" for u in urls)
    query = parse_qs(urlsplit(urls[-1]).query)
    assert query["traceId"] == [TRACE] and query["cursor"] == ["page two"]
    assert "fromStartTime" in query and "toStartTime" in query
    assert query["fields"] == ["core,basic,model,usage"]


@pytest.mark.parametrize("code,error", [(401, "AUTHENTICATION"), (403, "PERMISSION"),
    (404, "API_NOT_AVAILABLE"), (429, "RATE_LIMIT"), (503, "HTTP_ERROR")])
def test_http_error_codes_are_recorded(code, error):
    result = verifier.verify_langfuse(VALUES, RECORD, fetch=lambda *a, **kw: (code, {}, {}), sleep=lambda _: None)
    assert not result["verified"] and result["error_type"] == error
    assert result["attempts"][-1]["http_status"] == code
    assert len(result["attempts"]) == (3 if code == 503 else 1)


@pytest.mark.parametrize("row,expected,state", [
    (observation(costDetails={}), 1, "verified"), (observation(), 2, "awaiting_data"),
    (observation(isRootObservation=False), 1, "awaiting_data"),
    (observation(traceId="b" * 32), 1, "lookup_error")])
def test_missing_cost_partial_or_other_trace(row, expected, state):
    result = verifier.verify_langfuse(VALUES, {**RECORD, "response": {"llm_attempts": expected}},
        fetch=lambda *a, **kw: (200, {}, {"data": [row]}), sleep=lambda _: None)
    assert result["state"] == state
    if not row["costDetails"]:
        assert result["total_cost_usd"] is None


def test_connection_failure_is_safe_and_bounded():
    def fetch(*a, **kw):
        raise urllib.error.URLError("sensitive-content")
    result = verifier.verify_langfuse(VALUES, RECORD, fetch=fetch, sleep=lambda _: None)
    assert len(result["attempts"]) == 3 and result["error_type"] == "URLError"
    assert "sensitive-content" not in json.dumps(result) and VALUES["LANGFUSE_SECRET_KEY"] not in json.dumps(result)


def test_pagination_is_bounded_and_deduplicated():
    result = verifier.verify_langfuse(VALUES, RECORD, fetch=lambda *a, **kw:
        (200, {}, {"data": [observation()], "meta": {"cursor": "repeat"}}), sleep=lambda _: None)
    assert not result["verified"] and result["error_type"] == "PAGINATION_INCOMPLETE"
    assert result["generation_count"] == 1 and len(result["attempts"]) == 15


def test_http_error_body_and_redirect_are_not_exported(monkeypatch):
    class Opener:
        def open(self, request, **kwargs):
            raise urllib.error.HTTPError(request.full_url, 401, "sensitive-content", {}, None)
    monkeypatch.setattr(verifier.urllib.request, "build_opener", lambda *a: Opener())
    assert verifier.http_json("https://example.invalid") == (401, {}, {})
    assert verifier.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid") is None


def test_recheck_preserves_history_without_question_request(tmp_path, monkeypatch):
    history = tmp_path / "history.jsonl"
    original = json.dumps(RECORD) + "\n"
    history.write_text(original, encoding="utf-8")
    monkeypatch.setattr(verifier, "verify_langfuse", lambda *a: {"verified": True, "state": "verified"})
    monkeypatch.setattr(verifier, "http_json", lambda *a, **kw: pytest.fail("question must not be sent"))
    record = verifier.recheck(history, TRACE, VALUES)
    verifier.append_record(history, record)
    assert history.read_text(encoding="utf-8").startswith(original)
    assert record["pipeline_verified"] and record["question_requests"] == 0
    assert record["event_type"] == "verification_update" and "failure_stage" not in record


@pytest.mark.parametrize("status,db,stage", [(502, True, "question_request"), (200, False, "db_verification")])
def test_trace_receipt_does_not_hide_other_failures(monkeypatch, status, db, stage):
    monkeypatch.setattr(verifier, "verify_langfuse", lambda *a: {"verified": True, "state": "verified"})
    record = {**RECORD, "http_status": status, "db": {"verified": db}}
    verifier.finish_verification(record, VALUES)
    assert not record["pipeline_verified"] and record["verification_state"] == "unverified"
    assert record["failure_stage"] == stage
