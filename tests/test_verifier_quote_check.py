"""주장 속 인용부호 문구가 인용한 청크 원문에 실제로 있는지 결정적으로 검사한다."""
from hashlib import sha256

import pytest

from backend.contracts import Draft
from backend.graph import llm_adapters
from backend.graph.retrieval import normalize_hits

CHUNK_A = "synthetic-quote-c00001"
CHUNK_B = "synthetic-quote-c00002"
TEXT_A = "입력값은 「PreparedStatement」의 바인딩 변수로 전달한다."
TEXT_B = "오류 메시지에 시스템 정보를 노출하지 않는다."


def _hits():
    rows = []
    for rank, (chunk_id, text) in enumerate(((CHUNK_A, TEXT_A), (CHUNK_B, TEXT_B)), 1):
        rows.append({
            "chunk_id": chunk_id, "doc_id": "synthetic-quote", "source_sha256": "b" * 64,
            "text": text, "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
            "rank": rank, "score": 1.0, "retrieval_method": "synthetic",
        })
    return normalize_hits(rows)


def _verify(monkeypatch, claims):
    calls = []

    def invoke_structured(schema, **_kwargs):
        calls.append(True)
        return schema.model_validate({"valid": True, "reason": "fixture"})

    monkeypatch.setattr(llm_adapters, "_invoke_structured", invoke_structured)
    monkeypatch.setattr(llm_adapters, "_demo_request_context", lambda *_a, **_k: {})
    monkeypatch.setattr(llm_adapters, "_demo_source", lambda _runtime: "live")
    verifier = llm_adapters.create_workflow_adapters()["verifier"]
    draft = Draft(draft_id="d1", claims=claims)
    result = verifier(draft=draft, question="q", task="fix_plan", retrieval_hits=_hits(), runtime=None)
    return result, calls


def test_quote_found_in_cited_chunk_passes_to_model(monkeypatch):
    result, calls = _verify(monkeypatch, [
        {"text": '입력값은 "바인딩 변수"로 전달한다.', "citation_ids": [CHUNK_A]},
    ])
    assert result["valid"] is True
    assert calls == [True]


def test_quote_ignores_whitespace_differences(monkeypatch):
    result, _ = _verify(monkeypatch, [
        {"text": "“바인딩  변수 로 전달”해야 한다.", "citation_ids": [CHUNK_A]},
    ])
    assert result["valid"] is True


@pytest.mark.parametrize("quoted", ["“파라미터 쿼리”", '"파라미터 쿼리"', "「파라미터 쿼리」", "『파라미터 쿼리』"])
def test_quote_missing_from_cited_chunk_is_rejected_before_model(monkeypatch, quoted):
    result, calls = _verify(monkeypatch, [
        {"text": "오류 메시지를 숨긴다.", "citation_ids": [CHUNK_B]},
        {"text": f"입력값은 {quoted}로 처리한다.", "citation_ids": [CHUNK_A]},
    ])
    assert result["valid"] is False
    assert result["reason"] == "QUOTE_NOT_IN_CITED_SOURCE"
    assert result["issues"] == [{"kind": "citation_mismatch", "claim_number": 2, "citation_ref": CHUNK_A}]
    assert calls == []


def test_quote_present_only_in_uncited_candidate_is_rejected(monkeypatch):
    result, calls = _verify(monkeypatch, [
        {"text": "“시스템 정보”를 노출하지 않는다.", "citation_ids": [CHUNK_A]},
    ])
    assert result["reason"] == "QUOTE_NOT_IN_CITED_SOURCE"
    assert calls == []


def test_claim_without_quotes_or_apostrophes_is_left_to_model(monkeypatch):
    result, calls = _verify(monkeypatch, [
        {"text": "It's a user's input; bind it as a parameter.", "citation_ids": [CHUNK_A]},
    ])
    assert result["valid"] is True
    assert calls == [True]


def test_single_character_quotes_do_not_pair_across_text(monkeypatch):
    # 11/12 배포 G1 실측: "$"와 "#" 사이의 ' 기호는 '이 인용 문구로 잘못 뽑혀 정상 초안이 거절됐다.
    result, calls = _verify(monkeypatch, [
        {"text": '제공된 코드에서 "$" 기호는 "#" 기호로 대체되어야 합니다.', "citation_ids": [CHUNK_A]},
    ])
    assert result["valid"] is True
    assert calls == [True]


def test_missing_quote_after_single_character_quote_is_still_rejected(monkeypatch):
    result, calls = _verify(monkeypatch, [
        {"text": '"$" 대신 "파라미터 쿼리"를 쓴다.', "citation_ids": [CHUNK_A]},
    ])
    assert result["reason"] == "QUOTE_NOT_IN_CITED_SOURCE"
    assert calls == []
